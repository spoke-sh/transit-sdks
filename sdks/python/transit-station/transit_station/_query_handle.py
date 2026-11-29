"""Owned native connection shared by standalone query consumers."""
from __future__ import annotations

import ctypes as c
from pathlib import Path
from transit_client._native import Library, seed
from transit_client._worker import Worker
from transit_client.errors import native_error
from . import catalog_values as v


class QueryHandle:
    def __init__(self, url: str, seed_file: Path, config: bytes, native_directory: Path | None, phase: str) -> None:
        endpoint = v._text(url, 2048).encode()
        self._api = Library('station', Path(__file__).with_name('station-abi.json'), native_directory)
        self._worker = Worker(self._api.contract['minimum_stack_bytes'])
        self._handle = c.c_void_p()
        def create() -> None:
            key = seed(seed_file)
            try:
                status = self._api.lib.station_unified_query_create(1, endpoint, len(endpoint), key, config, len(config), c.byref(self._handle))
                if status: raise native_error(status, phase=phase)
            finally: c.memset(key, 0, 32)
        try:
            self._worker.call(create)
        except BaseException:
            self.close()
            raise

    def _destroy(self) -> None:
        self._api.lib.station_unified_query_destroy(self._handle)
        self._handle = c.c_void_p()

    def close(self) -> None:
        self._worker.close(self._destroy)
