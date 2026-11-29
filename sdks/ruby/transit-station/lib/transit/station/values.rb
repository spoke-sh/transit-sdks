# frozen_string_literal: true
module Transit
  module Station
    U64_MAX = (1 << 64) - 1
    I64_MIN = -(1 << 63)
    I64_MAX = (1 << 63) - 1
    module Value
      module_function
      # Diagnostic collections must not borrow a mutable decoded response.
      def diagnostic(value)
        Internal.validate!(Internal::SCHEMAS.fetch('Diagnostic'), value)
        copy = lambda do |item|
          case item
          when Hash then item.to_h { |key, child| [key.dup.freeze, copy.call(child)] }.freeze
          when Array then item.map { |child| copy.call(child) }.freeze
          when String then item.dup.freeze
          else item
          end
        end
        copy.call(value)
      end
      def codec_bound(codec, bound)
        unless %i[type_id version max_encoded_bytes encode decode].all? { |method| codec.respond_to?(method) }
          raise CodecError, 'Expected an explicit versioned codec'
        end
        raise CodecError, 'Codec type ID is empty' if Internal.text(codec.type_id).empty?
        Internal.integer(codec.version, max: (1 << 32) - 1)
        Internal.integer(codec.max_encoded_bytes, max: bound)
      rescue ArgumentError
        raise CodecError, 'Invalid codec contract'
      end
      def encode(codec, value, bound)
        size = codec_bound(codec, bound)
        Internal.bytes(codec.encode(value), size)
      rescue StandardError
        raise CodecError, 'Application encoding failed', cause: nil
      end
      def decode(codec, bytes, bound)
        size = codec_bound(codec, bound)
        codec.decode(Internal.bytes(bytes, size))
      rescue StandardError
        raise CodecError, 'Application decoding failed', cause: nil
      end
      def cursor(value) = value.nil? ? nil : Internal.text(value)
      def digest(value)
        raise IncompatibleNative, 'Invalid native digest' unless value.is_a?(Array) && value.length == 32
        value.map { |byte| Internal.integer(byte, min: 0, max: 255) }.pack('C*').freeze
      end
      def wide(value, min: 0, max: U64_MAX)
        raise IncompatibleNative, 'Invalid decimal integer' unless value.is_a?(String) && /\A-?(0|[1-9][0-9]*)\z/.match?(value)
        parsed = Internal.integer(Integer(value, 10), min: min, max: max)
        raise IncompatibleNative, 'Noncanonical decimal integer' unless parsed.to_s == value
        parsed
      end
      def version(value)
        ReadVersion.new(pid: value.fetch('pid'), input: value.fetch('input'), index: value.fetch('index'))
      end
      def version_wire(value)
        raise ArgumentError, 'Expected ReadVersion' unless value.is_a?(ReadVersion)
        { 'pid' => value.pid, 'input' => value.input, 'index' => value.index }
      end
    end
    ReadVersion = Data.define(:pid, :input, :index) do
      def initialize(pid:, input:, index:)
        super(pid: Internal.integer(pid), input: Internal.integer(input), index: Internal.integer(index, min: 0, max: 255))
      end
    end
  end
end
