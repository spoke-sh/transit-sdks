# frozen_string_literal: true
require 'transit/station'
require_relative 'sdk_examples/codecs'
require_relative 'sdk_examples/table_work'

module Transit
  module Examples
    class Counter
      def initialize(peer) = @peer = peer
      def handle(turn)
        message = COUNTER.decode(turn.body)
        previous = turn.get('total')
        total = previous ? U64.decode(previous) : 0
        case [turn.kind, message]
        in [:cast, Add]
          turn.put('total', U64.encode(total + message.value))
        in [:call, Read]
          raise HandlerError, 'Unexpected counter caller' unless turn.origin&.dig('actor', 'pid') == @peer.pid.to_s
          turn.reply(@peer, REPLY.encode(Total.new(value: total)))
        else
          raise HandlerError, 'Unexpected counter input'
        end
      end
    end

    class Requester
      def initialize(peer) = @peer = peer
      def handle(turn)
        message = REQUESTER.decode(turn.body)
        case [turn.kind, message]
        in [:cast, Start]
          raise HandlerError, 'Request already started' if turn.get('request')
          id = turn.call(@peer, COUNTER.encode(Read.new))
          turn.put('request', U64.encode(id))
        in [:reply, Total]
          saved = turn.get('request')
          unless saved && U64.decode(saved) == turn.correlation && turn.origin&.dig('actor', 'pid') == @peer.pid.to_s
            raise HandlerError, 'Unexpected counter reply'
          end
          turn.put('observed', U64.encode(message.value))
        else
          raise HandlerError, 'Unexpected requester input'
        end
      end
    end

    class TableService
      def initialize(binding) = @table = '"' + binding.table_name.gsub('"', '""') + '"'
      def handle(turn)
        raise HandlerError, 'Expected a Table mutation cast' unless turn.kind == :cast
        change = QUERY_SERVICE.decode(turn.body)
        case change
        when Delete
          turn.table("DELETE FROM #{@table} WHERE id = $1", parameters: [parameter(change.key)])
        when Insert, Update
          sql = change.is_a?(Insert) ? "INSERT INTO #{@table} (id, value) VALUES ($1, $2)" : "UPDATE #{@table} SET value = $2 WHERE id = $1"
          turn.table(sql, parameters: [parameter(change.key), change.value && parameter(change.value)])
        else
          raise HandlerError, 'Expected Insert, Update or Delete'
        end
      end
      private
      def parameter(value)
        {type: Station::Logical::Scalar.new(kind: :int64), atom: Station::Logical::Atom.new(kind: :signed, value: value)}
      end
    end
  end
end
