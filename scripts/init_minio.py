from storage.minio_service import get_minio_service

BUCKETS = {
    "reports": "Сгенерированные отчеты",
    "exports": "Экспортированные данные",
    "imports": "Загруженные файлы для импорта",
}

minio_client = get_minio_service().client

def initialize_minio_buckets():
    for bucket_name in BUCKETS.keys():
        if not minio_client.bucket_exists(bucket_name):
            minio_client.make_bucket(bucket_name)
            print(f"✅ Created bucket: {bucket_name}")