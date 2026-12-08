"""Non-destructive image framing shared by cover editing and i2MV."""
from pathlib import Path
from typing import Literal
from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, Field

IMAGE_KINDS=('image','album_cover','shorts_image','playlist_image','lyric_background')
RATIOS=('original','1:1','16:9','9:16','9:11','4:3','3:4','6:4','4:6')


class Framing(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
    zoom:float=Field(1,ge=1,le=6)
    x:float=Field(50,ge=0,le=100)
    y:float=Field(50,ge=0,le=100)


def crop_box(size,ratio,frame):
    width,height=size
    sw=min(width,height*ratio)/frame.zoom
    sh=sw/ratio
    x=(width-sw)*frame.x/100
    y=(height-sh)*frame.y/100
    return x,y,x+sw,y+sh


def full_image_box(size,ratio):
    """Output-aspect viewport containing every original pixel, including bars."""
    width,height=size
    sw=max(width,height*ratio);sh=sw/ratio
    x=(width-sw)/2;y=(height-sh)/2
    return x,y,x+sw,y+sh


async def upload_image(upload,folder,uid):
    suffix=Path(upload.filename or '').suffix.lower()
    if suffix not in ('.jpg','.jpeg','.png','.webp'):
        raise ValueError('PNG, JPG, WebP 이미지를 선택해 주세요.')
    source=folder/(uid+suffix)
    try:
        size=0
        with source.open('wb') as out:
            while chunk:=await upload.read(1024*1024):
                size+=len(chunk)
                if size>32*1024*1024:
                    raise ValueError('이미지는 최대 32 MB까지 지원합니다.')
                out.write(chunk)
        with Image.open(source) as raw:
            if raw.width*raw.height>40_000_000:
                raise ValueError('이미지는 4천만 화소 이하로 등록해 주세요.')
            picture=ImageOps.exif_transpose(raw).convert('RGB')
            picture.thumbnail((3840,3840))
            dest=folder/(uid+'.jpg')
            picture.save(dest,quality=95)
        if source!=dest:source.unlink()
        return dest
    except Exception:
        source.unlink(missing_ok=True)
        raise
