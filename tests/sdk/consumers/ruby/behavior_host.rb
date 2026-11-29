# frozen_string_literal: true
require 'transit/station'
C = Transit::Station::Catalog
L = Transit::Station::Logical
def check(value)
  raise 'Installed Station behavior assertion failed' unless value
end
scenario, url, seed, file = ARGV
check(Gem.loaded_specs.fetch('transit-station').full_gem_path.start_with?(ENV.fetch('GEM_HOME')))
binding = C::Behavior::Binding.restore(File.binread(file))
check(C::Behavior::Binding.restore(binding.save).save == binding.save)
config = Transit::ClientConfig.new(url: url, profile: :native_v1, timeout_ms: 10_000)
credential = Transit::Credential.new(realm: binding.connection.scope.resource.realm, principal: binding.principal, seed_file: seed)
expected = scenario == 'large' ? "\xff".b * 1024 : (0...128).map { |i| (i * 31 + 7) % 256 }.pack('C*')
C::Client.open(config, credential, binding.connection) do |client|
  session = client.bind_behavior(binding)
  check(session.progress.completed.zero?)
  handled = []
  failure = RuntimeError.new('deliberate callback failure')
  handle = proc do |turn|
    handled << turn
    check(turn.kind == :cast && turn.body == expected)
    Fiber.new do
      begin
        turn.put('detached', expected)
        raise 'Detached Fiber accepted a write'
      rescue Transit::Busy
      end
    end.resume
    check(turn.get('value').nil?)
    (scenario == 'large' ? %w[value two three four five six] : %w[value]).each { |key| turn.put(key, expected) }
    check(turn.get('value') == expected)
    exit!(86) if scenario == 'dispatch'
    field = L::Field.new(name: 'id', type: L::Scalar.new(kind: :int64), nullable: false, optional: false)
    atom = L::Atom.new(kind: :signed, value: 42)
    key = [{field: field, cell: L::Present.new(value: atom)}]
    check(turn.read_table(key).nil?)
    turn.table("INSERT INTO #{binding.table_name} (id) VALUES ($1)", parameters: [{type: field.type, atom: atom}])
    check(turn.read_table(key) == key)
    if %w[decision exception].include?(scenario)
      [13, 14].each do |byte|
        id = byte.chr.b * 16
        check(turn.document_head(id).nil?)
        root = { 'replica' => '00' * 16, 'sequence' => '0', 'ordinal' => 0 }
        change = { 'causal' => { 'replica' => '2a' * 16, 'sequence' => '1',
          'edits' => [{ 'object' => root, 'field' => 'status', 'observed' => [], 'value' => { 'string' => 'handled' } }] } }
        if byte == 13
          turn.change_document(id, merge_epoch: 1, base_revision: 0, change: change)
        else
          prepared = C::Documents.prepare_change(id, merge_epoch: 1, base_revision: 0, change: change)
          turn.write_document(prepared)
        end
        head = turn.document_head(id)
        check(head.document == id && head.revision == 1 && head.deleted_revision.nil?)
        if byte == 14
          turn.delete_document(head)
          check(turn.document_head(id).deleted_revision == 2)
        end
      end
    end
    turn.journal('handled')
    turn.emit(expected)
    raise failure if %w[stop exception].include?(scenario)
    if scenario == 'poison'
      begin
        turn.get('X'*1025)
        raise 'Oversized key accepted'
      rescue Transit::Error => error
        check(error.code == 'TablePayloadTooLarge')
      end
    end
  end
  result = :recovering
  begin
    16.times do
      break unless result == :recovering
      result = session.step(failure: scenario == 'stop' ? :stop : :block_input, &handle)
    end
  rescue C::Behavior::Uncertain => error
    check(scenario == 'stop' && error.binding.save == binding.save && error.claim_turn == handled.first.claim_turn)
  rescue RuntimeError => error
    check(%w[exception stop].include?(scenario) && error.equal?(failure))
  end
  progress = session.progress
  check(handled.size == 1)
  if %w[exception stop poison].include?(scenario)
    check(progress.completed.zero? && (scenario == 'stop' ? progress.pending : progress.blocked))
    check(result == :blocked) if scenario == 'poison'
  else
    check(result == :committed && progress.completed == 1)
  end
  if scenario == 'large'
    claim = handled.first.claim_turn
    check(session.release_input(claim) == session.release_input(claim))
  end
  begin
    handled.first.put('late', expected)
    raise 'Expired callback accepted a write'
  rescue Transit::TurnExpired
  end
end
