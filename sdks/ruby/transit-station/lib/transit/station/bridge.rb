# frozen_string_literal: true
module Transit
  module Station
    class Bridge
      attr_reader :port
      def self.local(native_host = nil) = new({ 'local_codec' => true }, native_host)
      def initialize(configuration, executable)
        unless executable
          require 'transit/native_station'
          raise IncompatibleNative, 'Native Station gem version mismatch' unless NativeStation::VERSION == '0.0.1'
          executable = NativeStation::HOST
        end
        schemas = Internal::SCHEMAS.merge(JSON.parse(File.binread(File.join(__dir__, 'schemas.json'))))
        contract = JSON.parse(File.binread(File.join(__dir__, 'contract.json')))
        limits = contract.fetch('limits')
        line_bound = configuration.key?('catalog_client') ? limits.fetch('catalog_line_bytes') : Internal::LIMITS.fetch('host_line_bytes')
        @port = Internal::Port.new(executable, configuration, schemas, 'HostRequest', line_bound: line_bound)
        begin
          definition = contract.fetch('definition')
          hello = port.request({ 'hello' => { 'definition' => definition } }, phase: :hello, response: 'HostIdentity')
          unless hello == { 'definition' => definition, 'host_version' => 1, 'station_version' => 1, 'transit_version' => 1 }
            raise IncompatibleNative, 'Native Station protocol definition mismatch'
          end
        rescue Exception
          port.close
          raise
        end
      rescue LoadError
        raise IncompatibleNative, 'Install transit-native-station 0.0.1 or supply native_host'
      end
      def document_codec(action)
        port.request({ 'document_codec' => action }, phase: :document_codec, response: 'DocumentCodecResult')
      end
      def unified_codec(action)
        port.request({ 'unified_query_codec' => action }, phase: :query_codec, response: 'UnifiedQueryCodecResult')
      end
      def unified_query(action, mutation: action.key?('submit'))
        port.request({ 'unified_query' => action }, phase: :unified_query, mutation: mutation, response: 'UnifiedQueryResult')
      end
      def catalog(action)
        mutation = action.key?('stage') || action.key?('admit') ||
          (action.key?('operation') && action.fetch('operation').fetch('command') != 'inspect') ||
          (action.key?('retention') && (action['retention'].key?('acquire') || action['retention'].key?('release')))
        port.request({ 'catalog' => action }, phase: :catalog, mutation: mutation, response: 'CatalogResult')
      end
      def http_codec(action)
        port.request({ 'http_codec' => action }, phase: :http_codec, response: 'HttpCodecResult')
      end
      def grpc_codec(action)
        port.request({ 'grpc_codec' => action }, phase: :grpc_codec, response: 'GrpcCodecResult')
      end
      def behavior(action)
        mutation = %w[bootstrap open finish fail retry_blocked release_input].any? { |tag| action.key?(tag) }
        port.request({ 'behavior' => action }, phase: :behavior, mutation: mutation, response: 'BehaviorResult')
      end
      def capture(action)
        port.request({ 'capture' => action }, phase: :capture, mutation: !action.key?('preparation_failure'), response: 'CaptureResult')
      end
      def replay(action)
        port.request({ 'replay' => action }, phase: :replay, response: 'ReplayResult')
      end
      def evidence = nil
      def close = port.close
    end
    private_constant :Bridge
    def self.encode_cast(value, codec:, native_host: nil)
      worker = Internal::Worker.new { Bridge.local(native_host) }
      begin
        bound = JSON.parse(File.binread(File.join(__dir__, 'contract.json'))).fetch('limits').fetch('frame_payload_bytes')
        bytes = Value.encode(codec, value, bound)
        worker.call do |bridge|
          encoded = bridge.port.request({ 'frame' => { 'kind' => 1, 'correlation' => '0', 'payload' => bytes.unpack1('H*') } }, phase: :encode_cast)
          Internal.unhex(encoded, bound + 13)
        end
      ensure
        worker.close
      end
    end
  end
end
