"""A counter and a durable requester over declared Station inboxes."""
import argparse
import json
from pathlib import Path
from transit_client.errors import HandlerError
from transit_station import Binding, Result, Session, Turn
from transit_station.catalog import Client
from .query import TableService
from .codecs import Add, Read, Start, Total, counter_codec, requester_codec, total_codec, u64

TOTAL, REQUEST, OBSERVED = b'total', b'request', b'observed'


class Counter:
    def __init__(self, requester: Binding):
        self.requester = requester.actor

    def handle(self, turn: Turn) -> None:
        incoming = turn.input
        message = counter_codec.decode(incoming.body)
        stored = turn.get(TOTAL)
        total = 0 if stored is None else u64.decode(stored)
        if incoming.kind == 'cast' and isinstance(message, Add):
            turn.put(TOTAL, u64.encode(total + message.value))
        elif incoming.kind == 'call' and isinstance(message, Read):
            if incoming.origin is None or incoming.origin.kind != 'actor' or incoming.origin.pid != self.requester.pid:
                raise HandlerError('Unexpected counter caller')
            turn.reply(self.requester.inbox, total_codec.encode(Total(total)))
        else:
            raise HandlerError('Unexpected counter message')


class Requester:
    def __init__(self, counter: Binding):
        self.counter = counter.actor

    def handle(self, turn: Turn) -> None:
        incoming = turn.input
        message = requester_codec.decode(incoming.body)
        if incoming.kind == 'cast' and isinstance(message, Start):
            if turn.get(REQUEST) is not None: raise HandlerError('Request already started')
            correlation = turn.call(self.counter.inbox, self.counter.pid, counter_codec.encode(Read()))
            turn.put(REQUEST, u64.encode(correlation))
        elif incoming.kind == 'reply' and isinstance(message, Total):
            saved = turn.get(REQUEST)
            if (saved is None or incoming.correlation != u64.decode(saved) or
                    incoming.origin is None or incoming.origin.kind != 'actor' or incoming.origin.pid != self.counter.pid):
                raise HandlerError('Unexpected counter reply')
            turn.put(OBSERVED, u64.encode(message.value))
        else:
            raise HandlerError('Unexpected requester message')


def consume(session: Session, handler: Counter | Requester | TableService, count: int) -> None:
    while count:
        event = session.open('stop')
        if isinstance(event, Result):
            if event == Result.RECOVERING:
                continue
            if event == Result.COMMITTED:
                print(json.dumps({'outcome': event.value}), flush=True)
                count -= 1
                continue
            raise RuntimeError(f'Station returned {event.value} before dispatch')
        try:
            handler.handle(event)
        except BaseException:
            event.fail()
            raise
        if event.finish() != Result.COMMITTED:
            raise RuntimeError('Turn outcome requires resolution through the saved binding')
        session.release_input(event.input.claim_turn)
        print(json.dumps({'turn': event.turn, 'claim_turn': event.input.claim_turn, 'outcome': 'committed'}), flush=True)
        count -= 1


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('role', choices=('service', 'requester', 'table'))
    parser.add_argument('config', type=Path)
    parser.add_argument('--commits', type=int, default=1)
    args = parser.parse_args()
    if args.commits < 1: parser.error('--commits must be positive')
    config = json.loads(args.config.read_text())
    binding = Binding.restore(json.dumps(config['binding']))
    peer = Binding.restore(json.dumps(config['peer_binding']))
    with Client(config['url'], binding.principal, Path(config['seed_file']), binding.actor.connection,
                service_url=config.get('service_url'), timeout_ms=config.get('timeout_ms', 5000)) as client:
        session = client.bind_behavior(binding)
        session.bootstrap()
        handler: Counter | Requester | TableService
        if args.role == 'service':
            handler = Counter(peer)
        elif args.role == 'requester':
            handler = Requester(peer)
        else:
            handler = TableService(binding)
        consume(session, handler, args.commits)


if __name__ == '__main__':
    main()
