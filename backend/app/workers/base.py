from abc import ABC, abstractmethod
import math


class BaseWorker(ABC):
    @abstractmethod
    async def poll(self) -> list[dict]:
        ...

    @property
    def rotation_cycles(self) -> int:
        """How many poll() calls are needed to cover all data sources.

        Workers that rotate through subsets override this to return
        ceil(total_items / items_per_poll).  Default is 1 (no rotation).
        """
        return 1

    @abstractmethod
    async def get_schedule(self) -> str:
        ...

    @abstractmethod
    def get_source_name(self) -> str:
        ...
