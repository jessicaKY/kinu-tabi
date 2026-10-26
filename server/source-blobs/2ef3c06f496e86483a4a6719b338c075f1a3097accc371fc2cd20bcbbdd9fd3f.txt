"""Select only a matching catalog image; never mistake a fixed belt for a selection."""


def catalog_preview(kimono, belt_id=None):
    if kimono['gender'] == 'FEMALE':
        variants = kimono.get('outfit_previews') or []
        if variants:
            return next((v['imageUrl'] for v in variants if v['beltId'] == belt_id), None)
        if belt_id:
            return None
    return kimono.get('outfit_preview_url') or kimono.get('image_url')
