# frozen_string_literal: true
require 'base64'
module Transit
  module Station
    module Catalog
      module Retained
        Reference = Data.define(:slot, :database, :schema, :data_object, :kind) do
          def initialize(slot:, database:, schema:, data_object:, kind:)
            saved = Values.text(slot, 16384)
            value = Values.object(JSON.parse(saved), %w[definition store upload job source request])
            Values.definition(value.fetch('definition'))
            store = Values.interpretation(value.fetch('store')).object
            if value.fetch('upload')
              upload = Values.interpretation(value.fetch('upload')).object
              raise ArgumentError, 'Incompatible upload store' if store == upload || store.scope != upload.scope || store.branch != upload.branch
            end
            job = Values.object(value.fetch('job'), %w[scope principal operation])
            raise ArgumentError, 'Different job and result catalogs' unless Values.scope(job.fetch('scope')) == store.scope
            Internal.integer(job.fetch('principal'), min: 0)
            Internal.integer(value.fetch('source'), min: 0, max: 0xffffffff)
            Values.decimal(job.fetch('operation'))
            Values.content(value.fetch('request'))
            ids = [database,schema,data_object].map { |v| Values.wide(v) }
            raise ArgumentError, 'Expected distinct policy objects' unless ids.uniq == ids
            Values.symbol(kind, %i[table kv document])
            super(slot: saved, database: database, schema: schema, data_object: data_object, kind: kind)
          end
        end
        Cursor = Data.define(:index, :rows, :previous, :done, :basis, :schema) do
          def initialize(index: 0, rows: 0, previous: '00'*32, done: false, basis: nil, schema: nil)
            Values.wide(index,min: 0); Values.wide(rows,min: 0)
            raise ArgumentError, 'Invalid terminal flag' unless [true,false].include?(done)
            Values.digest_hex(previous)
            if index.zero?
              raise ArgumentError, 'Invalid starting cursor' unless rows.zero? && !done && previous == '00'*32 && basis.nil? && schema.nil?
            else
              Values.digest_hex(basis); Values.digest_hex(schema)
            end
            super(index: index, rows: rows, previous: previous.dup.freeze, done: done, basis: basis&.dup&.freeze, schema: schema&.dup&.freeze)
          end
          def wire = {'index'=>index.to_s,'rows'=>rows.to_s,'done'=>done,'previous'=>previous,
                      'source'=>basis && {'basis'=>basis,'schema'=>schema}}
        end
        class Prepared
          attr_reader :data
          def initialize(data)
            @data = Values.text(data,16384)
            action = JSON.parse(@data).fetch('action')
            @cancelling = action == 'cancel' || (action.is_a?(Hash) && action.keys == ['cancel'])
            raise ArgumentError, 'Invalid retained request' unless @cancelling || action == 'status' || (action.is_a?(Hash) && action.keys == ['read'])
            freeze
          end
          def cancelling? = @cancelling
        end
        Page = Data.define(:arrow, :rows, :total, :cursor, :commitments)
        class Client
          def initialize(config, credential, connection, result_url:)
            unless credential.is_a?(Credential) && connection.is_a?(Catalog::Connection) && connection.scope.resource.realm == credential.realm
              raise ArgumentError, 'Expected the requester credential and catalog in one realm'
            end
            endpoint = ClientConfig.new(url: result_url, profile: :native_v1).url
            @worker = Internal::Worker.new do
              Bridge.new({'url'=>config.url,'seed_file'=>credential.seed_file,'query_client'=>{'timeout_ms'=>config.timeout_ms,
                'retained'=>{'url'=>endpoint,'connection'=>connection.wire(credential.principal)}}},config.native_host)
            end
          end
          def prepare_read(ref, cursor = Cursor.new)
            prepare('read'=>source(ref).merge('slot'=>JSON.parse(ref.slot),'cursor'=>cursor.wire))
          end
          def prepare_read_pair(first, second, cursor = Cursor.new)
            slot = JSON.parse(first.slot)
            raise ArgumentError, 'Retained sources refer to different query jobs' unless slot == JSON.parse(second.slot)
            prepare('read_pair'=>{'slot'=>slot,'cursor'=>cursor.wire,'sources'=>[source(first),source(second)]})
          end
          def source(ref)
            {'kind'=>ref.kind.to_s, 'authority'=>{'database'=>ref.database.to_s,'schema'=>ref.schema.to_s,'table'=>ref.data_object.to_s}}
          end
          private :source
          def prepare_status(first, second = nil)
            slot = JSON.parse(first.slot)
            refs = [first]
            if second
              raise ArgumentError, 'Retained sources refer to different query jobs' unless slot == JSON.parse(second.slot)
              refs << second
            end
            prepare('status'=>{'slot'=>slot,'sources'=>refs.map { |ref| source(ref) }})
          end
          def prepare_cancel(ref) = prepare('cancel'=>{'slot'=>JSON.parse(ref.slot),'database'=>ref.database.to_s})
          def send(work)
            raise ArgumentError, 'Expected signed retained work' unless work.is_a?(Prepared)
            reply = call({'send'=>work.data}, work.cancelling?)
            return Values.enum(Values.result(reply,'phase'), work.cancelling? ? %i[complete cancelled rejected] : %i[running complete cancelled rejected]) if reply.key?('phase')
            value = Values.object(Values.result(reply,'page'),%w[cursor basis schema rows total arrow commitments])
            c = Values.object(value.fetch('cursor'),%w[index rows previous done source])
            s = Values.object(c.fetch('source'),%w[basis schema])
            cursor = Cursor.new(index: Values.decimal(c.fetch('index')),rows: Values.decimal(c.fetch('rows'),min: 0),
              previous: c.fetch('previous'), done: c.fetch('done'), basis: s.fetch('basis'), schema: s.fetch('schema'))
            total = value.fetch('total') && Values.decimal(value.fetch('total'),min: 0)
            unless cursor.basis == value.fetch('basis') && cursor.schema == value.fetch('schema') && cursor.done == !total.nil? && (total.nil? || total == cursor.rows)
              raise IncompatibleNative, 'Invalid retained page evidence'
            end
            encoded = Internal.text(Values.result(value.fetch('arrow'),'base64'),87384)
            arrow = Internal.bytes(Base64.strict_decode64(encoded),65536).freeze
            members = value.fetch('commitments')
            unless members.nil? || (members.is_a?(Array) && members.length == 2)
              raise IncompatibleNative, 'Invalid retained source commitments'
            end
            commitments = Array(members).map { |digest| Values.digest_hex(digest) }.freeze
            Page.new(commitments: commitments,arrow: arrow,rows: Internal.integer(value.fetch('rows'),min: 0,max: 255),total: total,cursor: cursor)
          end
          def close = @worker.close
          private
          def call(action, mutation = false)
            @worker.call { |bridge| Values.result(bridge.unified_query({'retained'=>action},mutation: mutation),'retained') }
          end
          def prepare(action) = Prepared.new(Values.result(call(action),'prepared'))
        end
      end
    end
  end
end
