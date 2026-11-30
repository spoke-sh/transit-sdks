# frozen_string_literal: true
require 'transit/station'
require 'base64'
r = Transit::Station::Catalog::Retained
catalog = Transit::Station::Catalog
input = JSON.parse(STDIN.read)
cfg = input.fetch('config')
c = cfg.fetch('connection')
s = c.fetch('scope')
scope = catalog::Scope.new(resource: Transit::ResourceRef.new(realm: s.fetch('realm'),resource: s.fetch('resource')),catalog: Integer(s.fetch('catalog')))
conn = catalog::Connection.new(scope: scope, branch: Integer(c.fetch('branch')),role: c.fetch('role'), audience: c.fetch('audience'))
client = r::Client.new(Transit::ClientConfig.new(url: cfg.fetch('url'),profile: :native_v1,timeout_ms: 30_000),
  Transit::Credential.new(realm: s.fetch('realm'),principal: c.fetch('principal'),seed_file: cfg.fetch('seed')),conn,result_url: cfg.fetch('result'))
begin
  if input.key?('signed')
    reply = client.send(r::Prepared.new(input.fetch('signed')))
    output = if reply.is_a?(Symbol)
               {phase: reply.to_s}
             else
               cursor = reply.cursor
               {commitments: reply.commitments.map { |member| member.unpack1('H*') }, arrow: Base64.strict_encode64(reply.arrow),count: reply.rows,total: reply.total&.to_s,
                cursor: cursor.to_h.merge(index: cursor.index.to_s,rows: cursor.rows.to_s)}
             end
  else
    ref = input.fetch('reference')
    auth = ref.fetch('authority')
    reference = r::Reference.new(slot: JSON.generate(ref.fetch('slot')), database: Integer(auth.fetch('database')),schema: Integer(auth.fetch('schema')),data_object: Integer(auth.fetch('table')),kind: :table)
    prev = input['cursor']
    cursor = prev ? r::Cursor.new(**prev.transform_keys(&:to_sym).merge(index: Integer(prev.fetch('index')),rows: Integer(prev.fetch('rows')))) : r::Cursor.new
    work = if input.fetch('action') == 'cancel'
             client.prepare_cancel(reference)
           elsif (b = ref['secondary'])
             second = r::Reference.new(slot: reference.slot, database: Integer(b.fetch('database')),
                 schema: Integer(b.fetch('schema')), data_object: Integer(b.fetch('table')), kind: :kv)
             input['action'] == 'status' ? client.prepare_status(reference, second) : client.prepare_read_pair(reference, second, cursor)
           else
             input['action'] == 'status' ? client.prepare_status(reference) : client.prepare_read(reference,cursor)
           end
    output = {signed: work.data}
  end
  puts JSON.generate(output)
ensure
  client.close
end
