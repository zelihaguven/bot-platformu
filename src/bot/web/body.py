"""Form olmadan gelen dosya: ses kaydı ve fotoğraf."""

from fastapi import HTTPException, Request


async def read_body(request: Request, limit: int) -> bytes:
    """Form olarak alınmaz: form ayrıştırıcısı büyük dosyayı diske yazardı."""
    body = bytearray()
    async for part in request.stream():
        body += part
        if len(body) > limit:
            raise HTTPException(413)
    return bytes(body)
