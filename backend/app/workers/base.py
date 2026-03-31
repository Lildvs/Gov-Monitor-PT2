from abc import ABC, abstractmethod


class BaseWorker(ABC):
    @abstractmethod
    async def poll(self) -> list[dict]:
        ...

    @abstractmethod
    async def get_schedule(self) -> str:
        ...

    @abstractmethod
    def get_source_name(self) -> str:
        ...
