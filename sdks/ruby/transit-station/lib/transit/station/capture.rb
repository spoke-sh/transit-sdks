# frozen_string_literal: true
module Transit
  module Station
    module Catalog
      module Capture
        class Declaration
          attr_reader :save, :protocol, :max_members
          def self.restore(saved)
            value = Values.parse(Values.text(saved, 16_384))
            new(value)
          end
          def initialize(value)
            Values.validate('CaptureAction', { 'create' => value })
            Values.definition(value.fetch('definition'))
            %w[namespace id pid deadline_ms].each { |key| Values.decimal(value.fetch(key)) }
            Values.decimal(value.fetch('writer'), min: 0)
            %w[endpoint policy].each { |key| Values.digest_hex(value.fetch(key)) }
            @protocol = {1 => :http, 2 => :grpc}.fetch(value.fetch('protocol'))
            limits = value.fetch('limits')
            @max_members = Internal.integer(limits.fetch('segments'), max: (1 << 32) - 1)
            Internal.integer(limits.fetch('segment_bytes'), max: (1 << 32) - 1)
            Values.decimal(limits.fetch('capture_bytes'))
            @save = Values.text(JSON.generate(value), 16_384)
            freeze
          end
          def wire = Values.parse(save)
          def replay(chain) = Replay::Reference.new(capture: wire, chain: chain)
        end

        class Request
          attr_reader :declaration
          def initialize(declaration:, route:, trust_digest:, metadata:, data:)
            raise ArgumentError, 'Expected an Exchange declaration' unless declaration.is_a?(Declaration)
            @declaration = declaration
            route = Values.parse(Values.text(route, 65_536))
            raise ArgumentError, 'Use the installed trust digest' unless route.fetch('endpoint').fetch('ca_file', nil).nil?
            @route = JSON.generate(route).freeze
            @trust = trust_digest && Values.digest_hex(trust_digest).unpack1('H*').freeze
            @metadata = Internal.bytes(metadata, 8192).freeze
            raise ArgumentError, 'Expected canonical request metadata' if @metadata.empty?
            @data = Internal.bytes(data, declaration.protocol == :grpc ? 65_544 : 65_536).freeze
            freeze
          end
          def wire(ordinal)
            ordinal = Internal.integer(ordinal, min: 0, max: declaration.max_members - 1)
            field = declaration.protocol == :grpc ? 'batch' : 'body'
            { 'capture' => declaration.wire, 'ordinal' => ordinal, 'trust_digest' => @trust,
              'request' => { declaration.protocol.to_s => { 'route' => Values.parse(@route),
                'metadata' => Behavior.blob(@metadata), field => { 'base64' => Base64.strict_encode64(@data) } } } }
          end
          def inspect = '#<Transit::Station::Catalog::Capture::Request>'
        end

        PreparationFailure = Data.define(:declaration, :proposal, :input, :diagnostic) do
          def self.read(row, original)
            diagnostic = row.fetch('diagnostic')
            identity = diagnostic.fetch('identity')
            saved = original.wire
            unless diagnostic.fetch('code') == 'exchange.preparation_failed' && diagnostic.fetch('stage') == 'prepare' &&
                diagnostic.fetch('outcome') == 'not_applicable' && diagnostic.fetch('evidence') == 'domain_status' &&
                identity.fetch('domain') == 'exchange' && identity.fetch('id') == saved.fetch('id') && row.fetch('input') == saved.fetch('input')
              raise IncompatibleNative, 'Foreign capture preparation evidence'
            end
            new(declaration: Values.digest_hex(row.fetch('declaration')).unpack1('H*').freeze,
              proposal: Values.digest_hex(row.fetch('proposal')).unpack1('H*').freeze,
              input: JSON.generate(row.fetch('input')).freeze, diagnostic: JSON.parse(JSON.generate(diagnostic), freeze: true))
          end
        end
        class PreparationRefused < Transit::Error
          attr_reader :failure
          def initialize(failure)
            @failure = failure
            super('Exchange preparation was refused', phase: :prepare, code: 'exchange.preparation_failed', diagnostic: failure.diagnostic)
          end
        end
        Receipt = Data.define(:declaration, :ordinal, :last)
        Terminal = Data.define(:ordinal, :kind, :code)
        Failure = Data.define(:reason, :prefix)
        Outcome = Data.define(:declaration, :effect, :attempt, :disposition, :coverage, :terminal, :failure) do
          def self.read(response)
            row = Values.result(response, 'outcome')
            coverage = Replay::Coverage.read(row.fetch('coverage'))
            terminal = row.fetch('terminal')&.then do |entry|
              ordinal = Internal.integer(entry.fetch('ordinal'), min: 0, max: (1 << 32)-1)
              raise IncompatibleNative, 'Terminal ordinal differs from capture coverage' unless ordinal + 1 == coverage.members
              Terminal.new(ordinal: ordinal, kind: Internal.integer(entry.fetch('kind')), code: Internal.integer(entry.fetch('code')))
            end
            disposition = Values.enum(row.fetch('disposition'), %i[observed closed_unknown not_dispatched cancelled abandoned])
            effect = row.fetch('effect')&.then { |v| Values.decimal(v) }
            attempt = row.fetch('attempt')&.then { |v| Values.decimal(v) }
            if disposition == :observed && !(effect && attempt && terminal)
              raise IncompatibleNative, 'Observed Exchange has incomplete evidence'
            end
            failure = row.fetch('failure')&.then do |entry|
              Failure.new(reason: Values.text(entry.fetch('cause').fetch('reason'), 128), prefix: Replay::Coverage.read(entry.fetch('prefix')))
            end
            new(declaration: Values.digest_hex(row.fetch('capture')).unpack1('H*').freeze, effect: effect,
              attempt: attempt, disposition: disposition, coverage: coverage, terminal: terminal, failure: failure)
          end
        end

        Lineage = Data.define(:root, :parent, :child, :ordinal, :reason, :policy, :policy_revision,
                              :root_digest, :parent_digest, :child_digest, :request_digest, :root_input)

        class Uncertain < UnknownOutcome
          attr_reader :saved_action
          def initialize(saved, cause)
            @saved_action = saved
            super('Inspect the original Exchange declaration and request member', phase: :capture,
              status: cause.respond_to?(:status) ? cause.status : nil)
          end
        end
      end

      class Client
        def create_capture(original) = capture_control('create', original)
        def abandon_capture(original) = capture_control('abandon', original)
        def retire_capture(original) = capture_control('retire', original)
        def configure_capture_attempts(original, limit)
          raise ArgumentError, 'Expected an Exchange declaration' unless original.is_a?(Capture::Declaration)
          capture_action({ 'attempts' => { 'capture' => original.wire, 'limit' => Internal.integer(limit, min: 1, max: 0xffffffff) } }) do |reply|
            raise IncompatibleNative, 'Missing attempt budget receipt' unless reply == { 'done' => {} }
            nil
          end
        end
        def followup_capture(parent, reason, child)
          unless parent.is_a?(Capture::Request) && child.is_a?(Capture::Request) && parent.declaration.protocol == child.declaration.protocol &&
              %i[retry redirect reconcile cancel].include?(reason) && (reason == :retry || child.declaration.protocol == :http)
            raise ArgumentError, 'Invalid Exchange followup'
          end
          first = child.wire(0)
          before = parent.wire(0)
          action = { 'followup' => { 'parent' => before.fetch('capture'), 'reason' => reason.to_s,
                      'parent_http_route' => before.dig('request', 'http', 'route'), 'first' => first } }
          capture_action(action) do |reply|
            link = Values.result(reply, 'lineage')
            decision = link.fetch('decision')
            unless link.fetch('parent') == before.dig('capture','id') && link.fetch('child') == first.dig('capture','id') && decision.fetch('reason') == reason.to_s
              raise IncompatibleNative, 'Foreign Exchange lineage'
            end
            Capture::Lineage.new(root: Values.decimal(link.fetch('root')), parent: Values.decimal(link.fetch('parent')),
              child: Values.decimal(link.fetch('child')), ordinal: Internal.integer(link.fetch('ordinal'), min: 2, max: 0xffffffff),
              reason: reason, policy: Values.decimal(decision.fetch('policy')), policy_revision: Values.decimal(decision.fetch('revision')),
              root_digest: Values.digest_hex(link.fetch('root_digest')).freeze, parent_digest: Values.digest_hex(link.fetch('parent_digest')).freeze,
              child_digest: Values.digest_hex(link.fetch('child_digest')).freeze, request_digest: Values.digest_hex(decision.fetch('context')).freeze,
              root_input: JSON.generate(link.fetch('root_input')).freeze)
          end
        end
        def preparation_failure(original)
          raise ArgumentError, 'Expected an Exchange declaration' unless original.is_a?(Capture::Declaration)
          response = @worker.call { |bridge| bridge.capture({ 'preparation_failure' => original.wire }) }
          value = Values.result(response, 'preparation_failure')
          value && Capture::PreparationFailure.read(value, original)
        end
        def prepare_capture_member(request, ordinal)
          raise ArgumentError, 'Expected an Exchange request' unless request.is_a?(Capture::Request)
          capture_action({ 'prepare' => request.wire(ordinal) }) do |response|
            if response['preparation_failure']
              raise Capture::PreparationRefused.new(Capture::PreparationFailure.read(response.fetch('preparation_failure'), request.declaration))
            end
            member = Values.result(response, 'prepared')
            raise IncompatibleNative, 'Foreign Exchange member receipt' unless member.fetch('ordinal') == ordinal
            Capture::Receipt.new(declaration: Values.digest_hex(member.fetch('declaration')).unpack1('H*').freeze,
              ordinal: ordinal, last: Internal.boolean(member.fetch('last')))
          end
        end
        private
        def capture_control(name, original)
          raise ArgumentError, 'Expected an Exchange declaration' unless original.is_a?(Capture::Declaration)
          capture_action({ name => original.wire }) do |response|
            raise IncompatibleNative, 'Missing capture receipt' unless response == { 'done' => {} }
            nil
          end
        end
        def capture_action(action)
          Values.validate('CaptureAction', action)
          saved = JSON.generate(action).freeze
          begin
            response = @worker.call { |bridge| bridge.capture(action) }
          rescue UnknownOutcome, NoMemoryError => cause
            raise Capture::Uncertain.new(saved, cause), cause: cause
          end
          begin
            yield response
          rescue KeyError, TypeError, ArgumentError, IncompatibleNative, NoMemoryError => cause
            raise Capture::Uncertain.new(saved, cause), cause: cause
          end
        end
      end
    end
  end
end
