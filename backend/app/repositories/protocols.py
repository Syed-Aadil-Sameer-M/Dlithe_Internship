from typing import Protocol


class SupabaseResponse(Protocol):
    data: object


class SupabaseQuery(Protocol):
    def upsert(
        self,
        payload: dict[str, object] | list[dict[str, object]],
        on_conflict: str | None = None,
    ) -> "SupabaseQuery": ...

    def update(self, payload: dict[str, object]) -> "SupabaseQuery": ...

    def select(self, columns: str = "*") -> "SupabaseQuery": ...

    def single(self) -> "SupabaseQuery": ...

    def maybe_single(self) -> "SupabaseQuery": ...

    def eq(self, column: str, value: object) -> "SupabaseQuery": ...

    def execute(self) -> SupabaseResponse: ...


class SupabaseClientProtocol(Protocol):
    def table(self, table_name: str) -> SupabaseQuery: ...
