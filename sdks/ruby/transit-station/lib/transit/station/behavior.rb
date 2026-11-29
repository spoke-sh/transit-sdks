# frozen_string_literal: true
require 'base64'

module Transit
  module Station
    module Catalog
      module Behavior
        class Binding
          attr_reader :connection, :principal, :pid, :table_name, :save
          def self.restore(saved)
            raise ArgumentError, 'Oversize behavior binding' unless saved.is_a?(String) && saved.bytesize <= 65536
            new(Values.parse(saved))
          end
          def initialize(binding)
            Values.validate('BehaviorAction', { 'bind' => binding })
            actor, activation = binding.fetch_values('actor', 'activation')
            Values.definition(actor.fetch('definition'))
            conn = actor.fetch('connection')
            @connection = Connection.new(scope: Values.scope(conn.fetch('scope')), audience: conn.fetch('audience'),
              branch: Values.decimal(conn.fetch('branch')), role: conn.fetch('role'))
            @principal = Values.decimal(activation.fetch('principal'), min: 0)
            @pid = Values.decimal(actor.fetch('pid'))
            @table_name = Values.name(actor.fetch('table_name')).freeze
            matches_workload = if actor.fetch('workload_policy') == 'fixed'
                                 activation['workload'] == actor['workload']
                               else
                                 actor['workload'].nil? && !activation['workload'].nil?
                               end
            unless activation['realm'] == connection.scope.resource.realm.to_s && @principal == conn.fetch('principal') && activation['pid'] == actor['pid'] &&
                   activation['input'].nil? && activation['code'] == actor['code'] && matches_workload
              raise ArgumentError, 'Foreign Station activation'
            end
            Values.decimal(activation.fetch('generation'))
            @save = JSON.generate(binding).freeze
            freeze
          end
          def document = JSON.parse(save).fetch('actor').fetch('document')
          def inbox = JSON.parse(save).fetch('actor').fetch('inbox')
        end

        def self.blob(bytes) = { 'base64' => Base64.strict_encode64(Internal.bytes(bytes, 65536)) }
        def self.bytes(raw)
          value = Values.result(raw, 'base64')
          raise IncompatibleNative, 'Oversize Station bytes' unless value.is_a?(String) && value.bytesize <= 87384
          bytes = Base64.strict_decode64(value)
          raise IncompatibleNative, 'Oversize Station bytes' if bytes.bytesize > 65536
          bytes.freeze
        end
        class Uncertain < UnknownOutcome
          attr_reader :binding, :claim_turn
          def initialize(binding, claim_turn, cause)
            @binding, @claim_turn = binding, claim_turn
            super('Inspect the original Station binding after an uncertain operation', phase: cause.phase,
              code: cause.code, diagnostic: cause.diagnostic, status: cause.status)
          end
        end
        Progress = Data.define(:declaration, :initialized, :next_turn, :completed, :blocked, :retired, :pending)
        Operation = Data.define(:scope, :principal, :operation) do
          def self.read(value)
            new(scope: Values.scope(value.fetch('scope')), principal: Internal.integer(value.fetch('principal'), min: 0),
              operation: Values.decimal(value.fetch('operation')))
          end
        end
        class Session
          attr_reader :binding
          def initialize(binding, &send_action)
            @binding = binding
            @invoke = lambda do |action, claim_turn = nil|
              send_action.call(action)
            rescue UnknownOutcome => cause
              claim_turn ||= action['release_input']&.to_i
              raise Uncertain.new(binding, claim_turn, cause), cause: cause
            end
            Values.result(@invoke.call({ 'bind' => JSON.parse(binding.save) }), 'done')
          end
          def bootstrap = Values.result(@invoke.call({ 'bootstrap' => {} }), 'done')
          def retry_blocked = Values.result(@invoke.call({ 'retry_blocked' => {} }), 'done')
          def progress
            state = Values.result(@invoke.call({ 'inspect' => {} }), 'state')
            Progress.new(declaration: Values.digest_hex(state.fetch('declaration')), initialized: Internal.boolean(state.fetch('initialized')),
              next_turn: Values.decimal(state.fetch('next_turn')), completed: Values.decimal(state.fetch('completed'), min: 0),
              blocked: Internal.boolean(state.fetch('blocked')), retired: Internal.boolean(state.fetch('retired')),
              pending: state['pending'] && Operation.read(state['pending']))
          end
          def release_input(claim_turn)
            result = Values.result(@invoke.call({ 'release_input' => Values.wide(claim_turn).to_s }), 'released')
            receipt = result.fetch('release')
            unless receipt.dig('claim','claim','target') == binding.inbox &&
                   receipt.dig('operation','principal') == binding.principal &&
                   receipt.dig('operation','scope') == binding.connection.scope.wire &&
                   result.dig('accepted','partition') == receipt.dig('claim','accepted','partition') &&
                   Values.decimal(result.dig('accepted','next_lsn')) > Values.decimal(receipt.dig('claim','accepted','next_lsn'))
              raise Uncertain.new(binding, claim_turn, UnknownOutcome.new('Invalid Station release receipt', phase: :behavior))
            end
            Values.position(result.fetch('accepted'))
          rescue KeyError, ArgumentError, IncompatibleNative => cause
            raise Uncertain.new(binding, claim_turn, UnknownOutcome.new('Invalid Station release receipt', phase: :behavior)), cause: cause
          end
          def step(failure: :block_input)
            raise ArgumentError, 'Select stop or block_input' unless %i[stop block_input].include?(failure)
            result = @invoke.call({ 'open' => failure.to_s })
            return result.fetch('result').to_sym if result.key?('result')
            event = Values.result(result, 'ready')
            shape = JSON.parse(binding.save).fetch('activation')
            unless event.dig('source','target') == binding.inbox && event.dig('scope','principal') == shape['principal'] &&
                   event.dig('scope','generation') == shape['generation'] &&
                   Values.decimal(event.fetch('claim_turn')) <= Values.decimal(event.dig('scope','turn'))
              raise IncompatibleNative, 'Foreign Station callback'
            end
            completed = false
            turn = Turn.new(event, @invoke, binding.document)
            begin
              yield turn
              completed = true
            ensure
              turn.expire
              @invoke.call({ 'fail' => event.fetch('scope') }, turn.claim_turn) unless completed
            end
            Values.result(@invoke.call({ 'finish' => event.fetch('scope') }, turn.claim_turn), 'result').to_sym
          end
        end
        class DocumentHead
          attr_reader :document, :revision, :deleted_revision, :accepted, :unresolved_conflicts
          def initialize(head, selected, identity)
            kind, item = Values.variant(head)
            case kind
            when 'live'
              cut = item.fetch('cut')
              @unresolved_conflicts = Internal.integer(item.fetch('unresolved_conflicts'), min: 0, max: 65535)
            when 'deleted'
              cut = item.fetch('previous')
              @deleted_revision = Values.decimal(item.fetch('deleted_revision'))
              deletion = Values.position(item.fetch('accepted'))
            else
              raise IncompatibleNative, 'Unknown Document head'
            end
            partition = cut.fetch('target').fetch('partition')
            Values.definition(partition.fetch('definition'))
            current = Values.interpretation(selected.fetch('interpretation'))
            basis = Values.interpretation(partition.fetch('interpretation'))
            @accepted = Values.position(cut.fetch('accepted'))
            @revision = Values.decimal(cut.fetch('accepted_revision'))
            if partition.fetch('partition') != selected.fetch('partition') || basis.object != current.object ||
               basis.revision > current.revision || (basis.revision == current.revision && basis != current) ||
               cut.dig('target', 'document') != identity || accepted.next_lsn.zero? ||
               Values.decimal(cut.fetch('retained_from')) > revision
              raise IncompatibleNative, 'Document head outside the declared partition'
            end
            if deletion && (deletion.partition != accepted.partition || deletion.next_lsn <= accepted.next_lsn || deleted_revision != revision + 1)
              raise IncompatibleNative, 'Invalid Document tombstone'
            end
            Values.content(cut.fetch('state'))
            Values.decimal(cut.fetch('merge_epoch'))
            @document = [identity].pack('H*').freeze
            @cut, @selected = JSON.generate(cut).freeze, JSON.generate(selected).freeze
            freeze
          end
          def live_cut(selected)
            raise ArgumentError, 'Expected a live head from the declared partition' if deleted_revision || JSON.parse(@selected) != selected
            JSON.parse(@cut)
          end
        end

        class Turn
          attr_reader :body, :kind, :origin, :claim_turn, :turn, :correlation
          def initialize(event, invoke, partition)
            @document_partition = partition
            @scope, @invoke, @thread, @fiber = event.fetch('scope'), invoke, Thread.current, Fiber.current
            @claim_turn, @turn = Values.decimal(event.fetch('claim_turn')), Values.decimal(@scope.fetch('turn'))
            @body, @kind = Behavior.bytes(event.fetch('input')), event.fetch('kind').to_sym
            @correlation = Values.decimal(event.fetch('correlation'), min: 0)
            @origin = event.fetch('origin')
          end
          def expire = @invoke = nil
          def get(key)
            value = Values.result(work({ 'get' => Behavior.blob(key) }), 'value')
            value.nil? ? nil : Behavior.bytes(value)
          end
          def put(key, value) = done({ 'put' => { 'key' => Behavior.blob(key), 'value' => Behavior.blob(value) } })
          def delete(key) = done({ 'delete' => Behavior.blob(key) })
          def freeze_request(capture)
            raise ArgumentError, 'Expected an Exchange declaration' unless capture.is_a?(Capture::Declaration)
            done({ 'freeze_request' => capture.wire })
          end
          def complete_preparation(capture)
            raise ArgumentError, 'Expected an Exchange declaration' unless capture.is_a?(Capture::Declaration)
            response = work({ 'complete_preparation' => capture.wire })
            Capture::PreparationFailure.read(Values.result(response, 'not_dispatched'), capture)
          end
          def complete_caller(capture)
            raise ArgumentError, 'Expected an Exchange declaration' unless capture.is_a?(Capture::Declaration)
            Capture::Outcome.read(work({ 'complete_caller' => capture.wire }))
          end
          def journal(value) = done({ 'journal' => Behavior.blob(value) })
          def emit(value) = done({ 'emit' => Behavior.blob(value) })
          def table(sql, parameters: [])
            raise ArgumentError, 'Too many Table parameters' unless parameters.is_a?(Array) && parameters.length <= 128
            args = parameters.map { |v| v.nil? ? nil : { 'type' => Logical.type_wire(v.fetch(:type)), 'atom' => Logical.atom_wire(v.fetch(:atom)) } }
            done({ 'table' => { 'sql' => Values.text(sql, 65536), 'parameters' => args } })
          end
          def read_table(key)
            raise ArgumentError, 'Too many key columns' unless key.is_a?(Array) && key.length.between?(1,128)
            args = key.map { |v| { 'field' => Logical.field_wire(v.fetch(:field)), 'cell' => Logical.cell_wire(v.fetch(:cell)) } }
            row = Values.result(work({ 'read_table' => args }), 'row')
            return nil if row.nil?
            raise Transit::IncompatibleNative, 'Invalid Station Table row' unless row.is_a?(Array) && row.length <= 128
            row.map do |v|
              raise Transit::IncompatibleNative, 'Invalid Station Table cell' unless v.is_a?(Hash) && v.keys.sort == %w[cell field]
              { field: Logical.field_from_wire(v.fetch('field')), cell: Logical.cell_from_wire(v.fetch('cell')) }.freeze
            end.freeze
          end
          def document_head(document)
            identity = doc_id(document)
            raise ArgumentError, 'No declared Document partition' unless @document_partition
            head = Values.result(work({ 'document_head' => identity }), 'document_head')
            DocumentHead.new(head, @document_partition, identity) if head
          end
          def delete_document(head)
            raise ArgumentError, 'Expected a Document head' unless head.is_a?(DocumentHead)
            done({ 'document_delete' => head.live_cut(@document_partition) })
          end
          def change_document(document, merge_epoch:, base_revision:, change:, byte_limit: 65536)
            proposal = Documents.proposal(document, merge_epoch: merge_epoch, base_revision: base_revision, change: change, byte_limit: byte_limit)
            done({ 'document_change' => proposal })
          end
          def write_document(prepared)
            raise ArgumentError, 'Expected a prepared Document change' unless prepared.is_a?(Documents::PreparedChange)
            done({ 'document_mutation' => { 'definition' => DEFINITION, 'document' => doc_id(prepared.document),
              'lineage' => prepared.lineage, 'operations' => prepared.operations, 'payload' => Behavior.blob(prepared.payload) } })
          end
          def cast(peer, bytes) = done({ 'cast' => message(peer, bytes) })
          def call(peer, bytes, deadline_ms: nil, observer: nil)
            value = work({ 'call' => {'message' => message(peer, bytes), 'deadline_ms' => deadline_ms && Values.wide(deadline_ms).to_s,
                    'observer' => observer && Values.wide(observer).to_s} })
            Values.decimal(Values.result(value, 'correlation'))
          end
          def reply(peer, bytes) = done({ 'reply' => {'inbox' => peer.inbox, 'payload' => Behavior.blob(bytes)} })
          def cancel_wait(correlation) = done({ 'cancel_wait' => Values.wide(correlation).to_s })
          def waiting(correlation) = Values.result(work({ 'waiting' => Values.wide(correlation).to_s }), 'waiting')
          private
          def doc_id(value)
            raw = Internal.bytes(value, 16)
            raise ArgumentError, 'Expected nonzero Document identity' unless raw.bytesize == 16 && raw.bytes.any?(&:positive?)
            raw.unpack1('H*')
          end
          def message(peer, bytes)
            raise ArgumentError, 'Expected a declared destination' unless peer.is_a?(Binding)
            { 'inbox' => peer.inbox, 'pid' => peer.pid.to_s, 'payload' => Behavior.blob(bytes) }
          end
          def done(action) = Values.result(work(action), 'done')
          def work(action)
            raise TurnExpired, 'Station callback ended' unless @invoke
            raise Busy, 'A callback belongs to its executing thread and fiber' unless Thread.current == @thread && Fiber.current == @fiber
            @invoke.call({ 'apply' => { 'scope' => @scope, 'work' => action } })
          end
        end
      end
      class Client
        def bind_behavior(binding)
          raise ArgumentError, 'Foreign Station connection' unless binding.is_a?(Behavior::Binding) && binding.connection == connection &&
            binding.principal == @principal
          Behavior::Session.new(binding) { |action| @worker.call { |bridge| bridge.behavior(action) } }
        end
      end
    end
  end
end
