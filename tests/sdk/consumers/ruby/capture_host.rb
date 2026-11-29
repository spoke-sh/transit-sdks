# frozen_string_literal: true
require 'transit/station'
S = Transit::Station
C = S::Catalog
def check(value) = (raise 'Installed Exchange assertion failed' unless value)
def rejected
  yield
  raise 'Foreign or expired capture evidence accepted'
rescue Transit::UnknownOutcome
  raise
rescue Transit::Error
end
def frames(data, start)
  items = []
  while start < data.bytesize
    size = data.byteslice(start, 4).unpack1('V')
    start += 4
    check(size <= data.bytesize - start)
    items << data.byteslice(start, size)
    start += size
  end
  items
end
phase, url, base, namespace, revision, deadline, reader_principal = ARGV
read = ->(suffix) { File.binread("#{base}.#{suffix}") }
binding = C::Behavior::Binding.restore(read.call('binding'))
original = C::Capture::Declaration.restore(read.call('c-declaration'))
http = original.protocol == :http
replay = phase == 'replay'
principal = replay ? Integer(reader_principal) : binding.principal
check(!replay || principal != binding.principal)
resource = binding.connection.scope.resource
config = Transit::ClientConfig.new(url: url, profile: :native_v1, timeout_ms: 10_000)
credential = Transit::Credential.new(realm: resource.realm, principal: principal, seed_file: "#{base}.#{replay ? 'c-reader-seed' : 'seed'}")
status = Integer(read.call('status'))
C::Client.open(config, credential, binding.connection) do |client|
  if phase == 'attempts'
    client.create_capture(original)
    client.configure_capture_attempts(original, 2)
    next
  elsif phase == 'followup'
    request = ->(declaration) { C::Capture::Request.new(declaration: declaration, route: read.call('c-route'),
        trust_digest: read.call('c-trust').unpack1('H*'), metadata: read.call('metadata'), data: read.call('batch')) }
    parent = request.call(original)
    child = request.call(C::Capture::Declaration.restore(read.call('child')))
    link = client.followup_capture(parent, :retry, child)
    check(link.ordinal == 2 && link.root == link.parent && link.root != link.child)
    check(client.followup_capture(parent, :retry, child) == link)
    next
  end
  if replay
    rejected { client.open_replay(original.replay('00' * 32)) }
    reference = C::Replay::Reference.restore(original.replay(read.call('c-chain').unpack1('H*')).save)
    client.open_replay(reference) do |reader|
      expected = frames(read.call('expected'), 0)
      count = 0
      body = String.new(encoding: Encoding::BINARY)
      reader.coverage.members.times do |ordinal|
        member = reader.read
        check(member.is_a?(C::Replay::Member) && member.ordinal == ordinal && member.protocol == original.protocol)
        check(member.data.include?('{{secrets.peer@1}}')) if http && member.kind == :request_head
        count += 1 if member.kind == :response_message
        body << member.data if member.kind == :response_body
      end
      terminal = reader.read
      check(terminal.is_a?(C::Replay::Completion) && terminal.status == status && terminal.coverage == reader.coverage)
      check(count == (http ? 0 : expected.length) && body == expected.join)
      begin
        reader.read
        raise 'Repeated terminal'
      rescue Transit::Closed
      end
    end
    next
  end
  prepare = phase == 'prepare'
  check(prepare || phase == 'complete')
  if prepare
    if http
      header = S::HttpHeader.new(name: 'Authorization', value: [S::HttpLiteral.new(value: 'Bearer '), S::HttpSecretRef.new(binding: 'peer', version: 1)])
      template = S::HttpRequest.new(method: :post, target: [S::HttpLiteral.new(value: '/committed')], headers: [header])
      body = read.call('c-body')
      prepared = S.prepare_http(resource, Integer(namespace), template, body: body, endpoint_revision: Integer(revision), reconcile_before_ms: Integer(deadline))
      check(prepared.body == body)
      data = prepared.body
    else
      method = S::GrpcMethod.new(path: read.call('c-method'), shape: :unary, descriptor_digest: read.call('c-descriptor'))
      headers = [S::GrpcMetadata.new(name: 'authorization', value: S::GrpcSecretRef.new(binding: 'peer', version: 1)),
                 S::GrpcMetadata.new(name: 'x-original-bin', value: [0, 255, 128].pack('C*'))]
      batch = read.call('batch')
      prepared = S.prepare_grpc(resource, Integer(namespace), S::GrpcRequest.new(method: method, metadata: headers),
        messages: frames(batch, 8), endpoint_revision: Integer(revision), reconcile_before_ms: Integer(deadline))
      check(prepared.batch == batch)
      data = prepared.batch
    end
    check(prepared.metadata == read.call('metadata'))
    request = ->(trust) { C::Capture::Request.new(declaration: original, route: read.call('c-route'), trust_digest: trust,
                                                   metadata: prepared.metadata, data: data) }
    client.create_capture(original)
    rejected { client.prepare_capture_member(request.call('00' * 32), 0) }
    saved = request.call(read.call('c-trust').unpack1('H*'))
    digest = nil
    last = false
    original.max_members.times do |ordinal|
      receipt = client.prepare_capture_member(saved, ordinal)
      check(receipt.ordinal == ordinal && client.prepare_capture_member(saved, ordinal) == receipt)
      digest ||= receipt.declaration
      check(digest == receipt.declaration)
      if receipt.last
        last = true
        break
      end
    end
    check(last)
  end
  session = client.bind_behavior(binding)
  result = :recovering
  16.times do
    break unless result == :recovering
    result = session.step do |turn|
      if prepare
        %w[one two three four five].each { |key| turn.put(key, "\xff".b * 1024) } if http
        turn.freeze_request(original)
        turn.journal('capture request')
      else
        outcome = turn.complete_caller(original)
        turn.put('http-result', 'observed') if http
        check(outcome.disposition == :observed && outcome.effect.positive? && outcome.attempt.positive?)
        check(outcome.coverage.members.positive? && outcome.terminal.code == status + (http ? 0 : 1) && outcome.coverage.chain == read.call('c-chain').unpack1('H*'))
      end
    end
  end
  check(result == :committed)
end
