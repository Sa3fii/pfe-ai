import asyncio
from io import BytesIO

from minio import Minio
from minio.error import S3Error

from config.settings import settings


class MinioClient:
    def __init__(self) -> None:
        self._client = Minio(
            endpoint=settings.MINIO_ENDPOINT,
            access_key=settings.MINIO_ACCESS_KEY,
            secret_key=settings.MINIO_SECRET_KEY,
            secure=False,
        )
        self._bucket = settings.MINIO_BUCKET

    def check_bucket(self) -> None:
        exists = self._client.bucket_exists(self._bucket)
        if not exists:
            raise RuntimeError(
                f"MinIO bucket '{self._bucket}' does not exist"
            )

    async def get_file_bytes(self, key: str) -> tuple[bytes, str]:
        def _download() -> tuple[bytes, str]:
            try:
                response = self._client.get_object(self._bucket, key)
                data = response.read()
                response.close()
                response.release_conn()
            except S3Error as exc:
                if exc.code == "NoSuchKey":
                    raise FileNotFoundError(
                        f"MinIO key not found: {key}"
                    ) from exc
                raise
            filename = key.split("/")[-1]
            return data, filename

        return await asyncio.to_thread(_download)


minio_client = MinioClient()
