# One image, two embeds, one screenshot: what still proves what

We put a pointer to one of our media registrations inside a picture, using both file-level methods from the
[HBS image provenance spec](https://gist.github.com/TMerlini/ffd44a7f2e2f730cf2be51993bbfcd3e) (`@tunnckocore/hbs` 0.5.1),
then made copies and checked which layer still worked. One picture, run once on 2026-12-22.

The picture (`original.jpg`) is registered with us and its SHA-256 is anchored in Bitcoin block 980577:
[certificate](https://api.babyblueviper.com/media/e81b0d573337e3b9b8ef36d727fc77801545ce25121eb6f9f60557f1bbcc5dd2/certificate).
The embedded payload is 382 characters: that SHA-256, the block height, the id of our signed registration event and the check URL.

- **iTXt**: the same picture as PNG, with the payload in a metadata chunk (`invinoveritas:media-registration`).
- **Pixel**: the payload drawn as pixel text over a 40x40 miniature of the picture. This makes a new 677x677 image, not the original picture.
- **`/verify-media`**: our free lookup. It compares a 64-bit perceptual hash with registered images.

| Copy | iTXt decodes | Pixel text decodes | `/verify-media` finds the original |
|---|---|---|---|
| iTXt PNG, untouched | yes | - | yes |
| iTXt PNG, browser screenshot | **no** | - | yes |
| iTXt PNG, JPEG quality 85 | **no** | - | yes |
| iTXt PNG, half size | **no** | - | yes |
| iTXt PNG, top 60% only | **no** | - | **no** |
| Pixel PNG, untouched | - | yes | **no** |
| Pixel PNG, browser screenshot at 100% | - | yes | **no** |
| Pixel PNG, JPEG quality 85 | - | **no** | **no** |
| Pixel PNG, half size | - | **no** | **no** |
| Pixel PNG, top 60% only | - | yes (the text happened to fit in the part kept) | **no** |

"Decodes" means the HBS integrity check passed and the SHA-256 and block height were the ones we put in.

## What it shows
- The metadata chunk was lost in every copy we made. The lookup still found the original, except for the crop.
- The pixel text survived a 100% screenshot but not JPEG or resizing at these settings (HIGHSCRIPT, size 2, gap 3).
- When the lookup is all that is left, it says "appears to be a re-saved copy". That is a likeness, not proof of which came first.

## What it does not show
- An embedded pointer does not prove the picture carrying it is the registered one. Anyone can paste this payload into another picture.
  Compare the picture with the original it names.
- The registration proves these exact bytes existed by that block. It does not say who made the picture or that it is genuine.
- HBS integrity catches damage. It is not a signature.

## Run it
```
npm i --ignore-scripts @tunnckocore/hbs@0.5.1 sharp
node run.mjs make
node run.mjs check itxt.png pixel.png pixel_screenshot.png
curl -F "file=@itxt.png" https://api.babyblueviper.com/verify-media
```
