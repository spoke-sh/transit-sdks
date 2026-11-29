# frozen_string_literal: true
module Transit
  module Station
    module Catalog
      module Replay
        class Reference
          attr_reader :chain, :save
          def self.restore(saved)
            Values.text(saved, 16 * 1024)
            fields = Values.object(Values.parse(saved), %w[capture chain])
            new(capture: fields.fetch('capture'), chain: fields.fetch('chain'))
          end
          def initialize(capture:, chain:)
            Values.definition(capture.fetch('definition'))
            Values.digest_hex(chain)
            @chain = chain.dup.freeze
            @save = JSON.generate({ 'capture' => capture, 'chain' => chain }).freeze
            Values.text(@save, 16 * 1024)
            freeze
          end
        end
        Coverage = Data.define(:members, :bytes, :chain) do
          def self.read(value)
            new(members: Internal.integer(value.fetch('members'), min: 0, max: (1 << 32)-1),
              bytes: Values.decimal(value.fetch('bytes'), min: 0), chain: Values.digest_hex(value.fetch('chain')).unpack1('H*').freeze)
          end
        end
        Member = Data.define(:ordinal, :protocol, :kind, :data)
        Completion = Data.define(:protocol, :status, :coverage)
        class Reader
          attr_reader :coverage, :completion
          def initialize(reference, policy, &call)
            raise ArgumentError, 'Expected a replay reference' unless reference.is_a?(Reference)
            raise ArgumentError, 'Unknown replay policy' unless %i[captured require_unredacted].include?(policy)
            @guard = Mutex.new
            @call = call
            opened = Values.result(call.call({ 'open' => JSON.parse(reference.save).merge('policy' => policy.to_s) }), 'opened')
            @scope = Values.decimal(opened.fetch('scope')).to_s
            begin
              @coverage = Coverage.read(opened.fetch('coverage'))
              raise IncompatibleNative, 'Exchange chain changed' unless @coverage.chain == reference.chain
              @ordinal = @size = 0
            rescue Exception
              close
              raise
            end
          end
          def read
            exclusive do
              raise Closed, 'Exchange reader closed' if !@scope || @failed || completion
              begin
                next_item
              rescue Exception
                @failed = true
                raise
              end
            end
          end
          def next_item
            kind, value = Values.variant(@call.call({ 'next' => @scope }))
            case kind
            when 'member'
              ordinal = value.fetch('ordinal')
              protocol, label = Values.variant(value.fetch('kind'))
              data = Behavior.bytes(value.fetch('bytes'))
              unless ordinal == @ordinal && ordinal < coverage.members && data.bytesize <= 16384 &&
                     @size + data.bytesize <= coverage.bytes && %w[http grpc].include?(protocol) &&
                     (!@protocol || @protocol == protocol) && label.is_a?(String)
                raise IncompatibleNative, 'Exchange member differs from the opened transcript'
              end
              @protocol, @ordinal, @size = protocol, ordinal + 1, @size + data.bytesize
              Member.new(ordinal: ordinal, protocol: protocol.to_sym, kind: label.to_sym, data: data)
            when 'complete'
              protocol, terminal = Values.variant(value.fetch('terminal'))
              unless %w[http grpc].include?(protocol) && (!@protocol || @protocol == protocol) && @ordinal == coverage.members &&
                     @size == coverage.bytes && Coverage.read(value.fetch('coverage')) == coverage
                raise IncompatibleNative, 'Incomplete Exchange terminal coverage'
              end
              status = Internal.integer(terminal.fetch('status'), min: protocol == 'http' ? 200 : 0, max: protocol == 'http' ? 599 : 16)
              @completion = Completion.new(protocol: protocol.to_sym, status: status, coverage: coverage)
            else
              raise IncompatibleNative, 'Missing Exchange terminal'
            end
          end
          private :next_item
          def close
            exclusive do
              return unless @scope
              raise IncompatibleNative, 'Missing Exchange reader closure' unless @call.call({ 'close' => @scope }) == { 'closed' => {} }
              @scope = nil
            end
          end
          private
          def exclusive
            raise Busy, 'Exchange reader is in use' unless @guard.try_lock
            begin
              yield
            ensure
              @guard.unlock
            end
          end
        end
      end
      class Client
        def open_replay(reference, policy: :captured)
          reader = Replay::Reader.new(reference, policy) { |action| @worker.call { |bridge| bridge.replay(action) } }
          return reader unless block_given?
          begin
            yield reader
          ensure
            reader.close
          end
        end
      end
    end
  end
end
