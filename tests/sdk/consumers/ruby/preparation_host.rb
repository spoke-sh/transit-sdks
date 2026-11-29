# frozen_string_literal: true
require 'transit/station'
C = Transit::Station::Catalog
def check(test) = (raise 'Unexpected preparation evidence' unless test)
phase, url, base = ARGV
binding = C::Behavior::Binding.restore(File.read(base + '.binding'))
conn = binding.connection
config = Transit::ClientConfig.new(url: url, profile: :native_v1, timeout_ms: 30_000)
credential = Transit::Credential.new(realm: conn.scope.resource.realm, principal: binding.principal, seed_file: base + '.seed')
C::Client.open(config, credential, conn) do |client|
  failures = {}
  %w[http grpc].each do |kind|
    file = ->(field) { File.binread("#{base}.#{kind}.#{field}") }
    target = C::Capture::Declaration.restore(file.call('capture'))
    if phase == 'refuse'
      client.create_capture(target)
      check(client.preparation_failure(target).nil?)
      request = C::Capture::Request.new(declaration: target, route: file.call('route'), trust_digest: nil,
                                         metadata: file.call('metadata'), data: file.call('data'))
      2.times do
        begin
          client.prepare_capture_member(request, 0)
          raise 'Expected original refusal'
        rescue C::Capture::PreparationRefused => error
          check(client.preparation_failure(target) == error.failure)
        end
      end
    end
    failure = client.preparation_failure(target)
    check(failure.diagnostic.fetch('cause') == (kind == 'http' ? 'InvalidHttpRequest' : 'InvalidGrpcBatch'))
    check(JSON.parse(failure.input) == target.wire.fetch('input'))
    failures[target] = failure
  end
  if phase == 'complete'
    session = client.bind_behavior(binding)
    step = :recovering
    16.times do
      break unless step == :recovering
      step = session.step do |turn|
        failures.each { |target, failure| check(turn.complete_preparation(target) == failure) }
        turn.put('handled'.b, 'not_dispatched'.b)
      end
    end
    check(step == :committed)
  end
end
