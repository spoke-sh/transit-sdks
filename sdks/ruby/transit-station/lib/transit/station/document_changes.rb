# frozen_string_literal: true
module Transit
  module Station
    module Catalog
      module Documents
        class PreparedChange
          attr_reader :document, :operations, :payload
          def initialize(input, prepared)
            Values.definition(prepared.fetch('definition'))
            @document = Internal.unhex(input.fetch('document'), 16).freeze
            epoch = input.fetch('merge_epoch')
            base = input.fetch('base_revision')
            kind, change = Values.variant(input.fetch('change'))
            if kind == 'causal'
              sequence = Values.decimal(change.fetch('sequence'))
              replica = { 'id' => change.fetch('replica'), 'epoch' => epoch,
                'sequence' => sequence.to_s, 'preceding_sequence' => (sequence - 1).to_s }
              @operations = change.fetch('edits').size
            elsif kind == 'merge'
              parent = [change.fetch('left'), change.fetch('right')].map { |cut| Values.decimal(cut.fetch('through_revision')) }.min.to_s
              @operations = 1
            elsif kind == 'ordered'
              @operations = 1
            else
              raise ArgumentError, 'Unknown Document change profile'
            end
            lineage = { 'profile' => kind == 'causal' ? 'causal_crdt' : 'versioned', 'merge_epoch' => epoch,
              'base_revision' => base, 'parent_revision' => parent, 'replica' => replica, 'raw_span' => nil }
            @payload = Behavior.bytes(prepared.fetch('payload'))
            unless prepared.fetch('document') == input.fetch('document') && prepared.fetch('lineage') == lineage &&
                   operations == prepared.fetch('operations') && operations.between?(1, 65535) && payload.bytesize.between?(1, input.fetch('byte_limit'))
              raise IncompatibleNative, 'Prepared Document change differs from the proposal'
            end
            @lineage = JSON.generate(lineage).freeze
            freeze
          end
          def lineage = JSON.parse(@lineage)
        end

        def self.proposal(id, merge_epoch:, base_revision:, change:, byte_limit:)
          bytes = Internal.bytes(id, 16)
          raise ArgumentError, 'Expected a nonzero Document identity' unless bytes.bytesize == 16 && bytes.bytes.any?(&:positive?)
          { 'definition' => DEFINITION, 'document' => bytes.unpack1('H*'), 'merge_epoch' => Values.wide(merge_epoch).to_s,
            'base_revision' => Values.wide(base_revision, min: 0).to_s, 'change' => change, 'byte_limit' => Internal.integer(byte_limit, max: 65536) }
        end
        def self.prepare_change(id, merge_epoch:, base_revision:, change:, byte_limit: 65536, native_host: nil)
          original = proposal(id, merge_epoch: merge_epoch, base_revision: base_revision, change: change, byte_limit: byte_limit)
          worker = Internal::Worker.new { Bridge.local(native_host) }
          begin
            result = worker.call { |bridge| bridge.document_codec({ 'prepare' => original }) }
            PreparedChange.new(original, Values.result(result, 'prepared'))
          ensure
            worker.close
          end
        end
      end
    end
  end
end
