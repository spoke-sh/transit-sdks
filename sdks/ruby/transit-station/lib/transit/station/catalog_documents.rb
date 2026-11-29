# frozen_string_literal: true
require_relative 'catalog_values'

module Transit
  module Station
    module Catalog
      module Documents
        PROFILES = %i[versioned causal_crdt].freeze
        REPRESENTATIONS = %i[tree sql_row].freeze
        COLLATIONS = %i[utf8_binary ascii_ci ebcdic_cp037].freeze
        REASONS = %i[none name_conflict object_conflict stale_definition dependency].freeze
        PHASES = %i[admitted initializing complete rejected cancelled].freeze

        Policy = Data.define(:partitions, :key_column, :profile, :frequent_path_threshold, :max_shredded_columns,
                             :default_collation, :max_age_ms, :merge_window_revisions, :representation) do
          def initialize(partitions:, key_column:, profile:, frequent_path_threshold:, max_shredded_columns:, default_collation:,
                         max_age_ms: nil, merge_window_revisions: nil, representation: :tree)
            Internal.integer(partitions, max: 0xffffffff)
            Values.symbol(representation, REPRESENTATIONS)
            Values.symbol(profile, PROFILES)
            Values.symbol(default_collation, COLLATIONS)
            Internal.integer(frequent_path_threshold, max: 4096)
            Internal.integer(max_shredded_columns, max: 256)
            [key_column, max_age_ms, merge_window_revisions].compact.each { |value| Values.wide(value) }
            super
          end

          def wire
            { 'partitioning' => { 'count' => partitions, 'key_column' => key_column&.to_s, 'hash' => 'sha256_64' },
              'representation' => representation.to_s, 'profile' => profile.to_s, 'shredding' => { 'frequent_path_threshold' => frequent_path_threshold,
              'max_shredded_columns' => max_shredded_columns, 'default_collation' => default_collation.to_s },
              'retention' => { 'max_age_ms' => max_age_ms&.to_s, 'merge_window_revisions' => merge_window_revisions&.to_s } }
          end

          def self.restore(value)
            part, shred, retention = value.fetch('partitioning'), value.fetch('shredding'), value.fetch('retention')
            wide = ->(n) { Values.optional(n) { |v| Values.decimal(v) } }
            policy = new(partitions: part.fetch('count'), key_column: wide.call(part.fetch('key_column')),
                         profile: Values.enum(value.fetch('profile'), PROFILES), representation: Values.enum(value.fetch('representation'), REPRESENTATIONS),
                         frequent_path_threshold: shred.fetch('frequent_path_threshold'), max_shredded_columns: shred.fetch('max_shredded_columns'),
                         default_collation: Values.enum(shred.fetch('default_collation'), COLLATIONS),
                         max_age_ms: wide.call(retention.fetch('max_age_ms')), merge_window_revisions: wide.call(retention.fetch('merge_window_revisions')))
            raise ArgumentError, 'Invalid Document policy' unless policy.wire == value
            policy
          end
        end
        Limits = Data.define(:change_bytes, :operations_per_change, :path_depth, :read_steps, :read_bytes, :unresolved_conflicts) do
          def initialize(**values)
            super
            to_h.each { |k, v| Internal.integer(v, max: %i[operations_per_change path_depth unresolved_conflicts].include?(k) ? 65535 : 0xffffffff) }
          end
          def wire = to_h.transform_keys(&:to_s)
        end
        def self.expected(value)
          Values.typed(value, Interpretation)
          { 'object' => Values.typed(value.object, ObjectIdentity).wire, 'revision' => Values.wide(value.revision).to_s,
            'digest' => Values.digest(value.digest).unpack1('H*') }
        end
        Create = Data.define(:owner, :schema, :policy, :limits) do
          def wire = { 'create' => { 'owner' => Internal.integer(owner, min: 0), 'schema' => Values.typed(schema, Schema).wire,
            'configuration' => Values.typed(policy, Policy).wire, 'limits' => Values.typed(limits, Limits).wire } }
        end
        Alter = Data.define(:expected, :policy, :limits) do
          def wire = { 'alter' => { 'expected' => Documents.expected(expected), 'configuration' => Values.typed(policy, Policy).wire,
            'limits' => Values.typed(limits, Limits).wire } }
        end
        Rename = Data.define(:expected, :name) do
          def wire = { 'rename' => { 'expected' => Documents.expected(expected), 'name' => Values.name(name) } }
        end
        Drop = Data.define(:expected) do
          def wire = { 'drop' => Documents.expected(expected) }
        end

        class Original < Saved
          def connection = Values.connection(wire.fetch('connection'))
          def principal = wire.fetch('connection').fetch('principal')
          private
          def validate(raw)
            Values.action({ 'documents' => { 'preview' => raw } })
            Values.definition(raw.fetch('definition'))
            binding, caller = raw.fetch('binding'), raw.fetch('connection')
            Values.check_binding(binding, Values.connection(caller), caller.fetch('principal'))
            body = Values.text(raw.fetch('original').fetch('base64'), LIMITS.fetch('catalog_action_bytes'))
            unless %w[create alter rename drop].include?(binding.fetch('action')) && binding.fetch('expected_data').nil? &&
                [body.unpack1('m0')].pack('m0') == body
              raise ArgumentError, 'Invalid saved Document declaration'
            end
          end
        end

        Declaration = Data.define(:namespace, :name, :authorization, :interpretation, :policy, :limits, :retired, :first_partition) do
          def self.restore(value)
            stored, seed = value.fetch('stored'), value.fetch('seed')
            decode = lambda do |record|
              d = record.fetch('declaration')
              Values.definition(d.fetch('definition'))
              basis = Values.interpretation(d.fetch('interpretation'))
              raise ArgumentError, 'Changed Document digest' unless Values.content(record.fetch('content')).sha256 == basis.digest
              [basis, Policy.restore(d.fetch('configuration')), Limits.new(**d.fetch('limits').transform_keys(&:to_sym)), Values.content(d.fetch('schema'))]
            end
            current, policy, limits, = decode.call(stored)
            genesis, genesis_policy, = decode.call(seed)
            initialization = value.fetch('initialization')
            Internal.integer(initialization.fetch('principal'), min: 0)
            Values.decimal(initialization.fetch('operation'))
            unless genesis.object == current.object && genesis.revision == 1 && seed.fetch('retired') == false && genesis_policy.representation == policy.representation &&
                genesis_policy.profile == policy.profile && genesis_policy.default_collation == policy.default_collation &&
                (current.revision != 1 || seed == stored) &&
                Values.scope(initialization.fetch('scope')) == current.object.scope &&
                seed.dig('declaration', 'configuration', 'partitioning') == stored.dig('declaration', 'configuration', 'partitioning')
              raise ArgumentError, 'Changed Document genesis'
            end
            first = Values.decimal(value.fetch('first_partition'))
            Values.wide(first + policy.partitions - 1)
            new(namespace: Internal.integer(value.fetch('namespace')), name: Values.name(value.fetch('name')),
                authorization: Internal.integer(value.fetch('authorization')), interpretation: current, policy: policy, limits: limits,
                retired: Internal.boolean(stored.fetch('retired')), first_partition: first)
          end
        end
        Metadata = Data.define(:declaration, :schema)
        Preview = Data.define(:position, :current, :reason)
        Operation = Data.define(:phase, :reason, :position, :partition_count, :initialized, :resulting) do
          def self.restore(value, original)
            binding = original.wire.fetch('binding')
            raise ArgumentError, 'Changed Document operation' unless binding == value.fetch('binding')
            action = binding.fetch('action')
            phase = Values.enum(value.fetch('phase'), PHASES)
            reason = Values.enum(value.fetch('reason'), REASONS)
            count = Internal.integer(value.fetch('partition_count'), min: 0, max: 0xffffffff)
            initialized = Internal.integer(value.fetch('initialized'), min: 0, max: count)
            first = Values.decimal(value.fetch('first_partition'), min: 0)
            result = Values.optional(value.fetch('resulting')) { |v| Declaration.restore(v) }
            Values.content(value.fetch('intent'))
            owner = Values.optional(value.fetch('owner')) { |v| Internal.integer(v, min: 0) }
            name, ns = Values.name(value.fetch('name')), Internal.integer(value.fetch('namespace'))
            unless (action == 'create') == !owner.nil? && (phase == :rejected) == (reason != :none) &&
                count.zero? == first.zero? && (count > 0 || phase == :rejected) && (action == 'create' || initialized.zero?) &&
                (phase != :admitted || (result.nil? && initialized.zero?)) &&
                (phase != :complete || (result && (action != 'create' || initialized == count))) &&
                (phase != :initializing || (result && action == 'create' && initialized < count))
              raise ArgumentError, 'Invalid Document progress'
            end
            if result && (result.interpretation.object.wire != binding.fetch('target') || result.first_partition != first ||
                result.name != name || result.namespace != ns || result.policy.partitions != count ||
                (phase == :complete && result.retired != (action == 'drop')))
              raise ArgumentError, 'Changed Document operation result'
            end
            new(phase: phase, reason: reason, position: Values.position(value.fetch('position')), partition_count: count, initialized: initialized, resulting: result)
          end
        end
      end

      class Client
        def prepare_document(name, identity, change)
          Values.typed(identity, Identity)
          unless [Documents::Create, Documents::Alter, Documents::Rename, Documents::Drop].any? { |t| change.is_a?(t) }
            raise ArgumentError, 'Expected typed Document declaration'
          end
          action = change.wire
          expected = change.is_a?(Documents::Create) ? nil : Documents.expected(change.expected)
          target = change.is_a?(Documents::Create) ? change.schema.object : change.expected.object.object
          read({ 'documents' => { 'prepare' => { 'name' => Values.name(name), 'definition' => DEFINITION, 'namespace' => identity.namespace,
            'operation' => identity.operation.to_s, 'action' => action } } }, %w[documents prepared]) do |v|
            saved = Documents::Original.restore(JSON.generate(v))
            check_owner(saved)
            binding = v.fetch('binding')
            unless binding.dig('identity', 'operation') == identity.operation.to_s && action.key?(binding.fetch('action')) &&
                binding.fetch('expected_definition') == expected && binding.dig('target', 'object') == target.to_s
              raise IncompatibleNative, 'Changed prepared Document declaration'
            end
            saved
          end
        end
        def lookup_document(name, namespace: 1)
          name, namespace = Values.name(name), Internal.integer(namespace)
          read({ 'documents' => { 'lookup' => { 'name' => name, 'namespace' => namespace } } }, %w[documents lookup]) do |v|
            next nil if v.nil?
            entry = Documents::Declaration.restore(v.fetch('declaration'))
            schema = Values.schema(v.fetch('schema'))
            Values.owns(connection, entry.interpretation.object)
            unless entry.name == name && entry.namespace == namespace && schema.object == entry.interpretation.object.object
              raise IncompatibleNative, 'Changed Document lookup identity'
            end
            Documents::Metadata.new(declaration: entry, schema: schema)
          end
        end
        def preview_document(original)
          check_owner(Values.typed(original, Documents::Original))
          read({ 'documents' => { 'preview' => original.wire } }, %w[documents preview]) do |v|
            raise IncompatibleNative, 'Changed Document preview' unless v.fetch('binding') == original.wire.fetch('binding')
            Documents::Preview.new(position: Values.position(v.fetch('position')), reason: Values.enum(v.fetch('reason'), Documents::REASONS),
                                   current: Values.optional(v.fetch('current')) { |entry| Documents::Declaration.restore(entry) })
          end
        end
        def document_operation(original, command, steps: 32)
          check_owner(Values.typed(original, Documents::Original))
          tag = Values.symbol(command, %i[admit inspect execute cancel])
          action = if command == :admit
                     { 'admit' => original.wire }
                   else
                     { 'operation' => { 'original' => original.wire, 'command' => tag, 'steps' => Internal.integer(steps, max: 256) } }
                   end
          read({ 'documents' => action }, %w[documents operation], original: command == :inspect ? nil : original) do |v|
            next nil if command == :inspect && v.nil?
            Documents::Operation.restore(v, original)
          end
        end
      end
    end
  end
end
