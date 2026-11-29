"""Apply a Queue input to the declared Table and read an independently retained query."""
from collections.abc import Callable
from transit_client.errors import HandlerError
from transit_station import Binding, Turn
from transit_station import logical_values as logical
from transit_station import relational
from .codecs import Delete, Insert, Update, query_service_codec


class TableService:
    def __init__(self, binding: Binding) -> None:
        self.table_name = '"' + binding.actor.table_name.replace('"', '""') + '"'

    def handle(self, turn: Turn) -> None:
        if turn.input.kind != 'cast':
            raise HandlerError('Expected a Table mutation cast')
        change = query_service_codec.decode(turn.input.body)
        def parameter(value: int) -> tuple[logical.Descriptor, logical.Atom]:
            return logical.ScalarType('int64'), logical.Atom('signed', value)
        if isinstance(change, Delete):
            turn.table(f'DELETE FROM {self.table_name} WHERE id = $1', (parameter(change.key),))
        elif isinstance(change, (Insert, Update)):
            parameters = (parameter(change.key), None if change.value is None else parameter(change.value))
            sql = (f'INSERT INTO {self.table_name} (id, value) VALUES ($1, $2)' if isinstance(change, Insert)
                   else f'UPDATE {self.table_name} SET value = $2 WHERE id = $1')
            turn.table(sql, parameters)
        else:
            raise HandlerError('Expected Insert, Update or Delete')


def read_rows(client: relational.Client, reference: relational.Reference, first_ordinal: int,
              consume: Callable[[relational.Row], None]) -> int:
    """Consume bounded pages of the original retained query and return its terminal count."""
    ordinal = first_ordinal
    while True:
        page = client.page(reference, ordinal)
        if page.complete_coverage:
            return ordinal
        if page.row is None:
            raise RuntimeError('Missing retained query row')
        consume(page.row)
        ordinal += 1
