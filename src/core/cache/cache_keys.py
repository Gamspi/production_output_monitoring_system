from enum import StrEnum


class CachePrefix(StrEnum):
    BATCH_DETAIL = "batch_detail"
    BATCH_LIST = "batches_list"
    BATCH_STATISTICS = "batch_statistics"
    DASHBOARD_STATS = "dashboard_stats"


