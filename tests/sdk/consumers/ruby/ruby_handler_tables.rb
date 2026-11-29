# frozen_string_literal: true
require 'transit/station'
C = Transit::Station::Catalog
L = Transit::Station::Logical

def check(value)
  raise 'Unexpected callback Table value' unless value
end

def rejects(kind)
  begin
    yield
  rescue kind
    return
  end
  raise "Expected #{kind}"
end

event = { 'scope' => { 'handle' => 'ac' * 16, 'declaration' => 'cd' * 32,
                       'principal' => '5', 'generation' => '1', 'turn' => '2' },
          'claim_turn' => '1', 'kind' => 'cast', 'input' => { 'base64' => 'YWJj' },
          'correlation' => '0', 'origin' => nil }
maximum = (1 << 63) - 1
signed = L::Scalar.new(kind: :int64)
key = [{ field: L::Field.new(name: 'id', type: signed, nullable: false, optional: false),
         cell: L::Present.new(value: L::Atom.new(kind: :signed, value: maximum)) }]
tags = { field: L::Field.new(name: 'tags', type: L::List.new(element: L::Element.new(type: L::Scalar.new(kind: :binary), nullable: true))),
         cell: L::Present.new(value: L::Sequence.new(kind: :list, cells: [L::Null.new, L::Present.new(value: L::Atom.new(kind: :binary, value: "\x00\xff".b))])) }
row = [*key, tags].map { |v| { 'field' => L.field_wire(v[:field]), 'cell' => L.cell_wire(v[:cell]) } }
calls = []
response = nil
invoke = lambda do |action|
  calls << action
  check(action.fetch('apply').fetch('scope') == event['scope'])
  action['apply']['work'].key?('read_table') ? { 'row' => response } : { 'done' => {} }
end
turn = C::Behavior::Turn.new(event, invoke, nil)
check(turn.read_table(key).nil?)
response = JSON.parse(JSON.generate(row))
owned = turn.read_table(key)
response.clear
check(owned == [*key, tags] && owned.frozen?)
sql = 'UPDATE items SET amount = $1, optional = $2 WHERE id = $3'
decimal = L::Decimal.new(precision: 38, scale: 2)
turn.table(sql, parameters: [{ type: decimal, atom: L::Atom.new(kind: :decimal, value: 10**30) }, nil,
                             { type: signed, atom: L::Atom.new(kind: :signed, value: maximum) }])
check(calls.last['apply']['work']['table'] == { 'sql' => sql, 'parameters' => [
  { 'type' => L.type_wire(decimal), 'atom' => { 'decimal' => (10**30).to_s } }, nil,
  { 'type' => { 'int64' => {} }, 'atom' => { 'signed' => maximum.to_s } }
] })
turn.table('SELECT $1', parameters: Array.new(128))
count = calls.length
rejects(ArgumentError) { turn.table(sql, parameters: Array.new(129)) }
rejects(ArgumentError) { turn.read_table(key * 129) }
rejects(ArgumentError) { turn.read_table([]) }
check(count == calls.length)
[row * 65, [row.first.merge('extra' => true)], 'bad'].each do |bad|
  response = bad
  rejects(Transit::IncompatibleNative) { turn.read_table(key) }
end
turn.expire
rejects(Transit::TurnExpired) { turn.read_table(key) }
puts 'Scoped Table parameters, nullable nested rows, full-width scalars, budgets and expiry passed.'
