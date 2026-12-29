# Images, audio, video and PDFs

You can give a chat a file, and YUYUTSAVA can open one itself and see what is in it.

## Giving it a file

| Where | How |
|---|---|
| App chat, and Tinker on a TODO | Paste it, drop it on the chat, or use **+** |
| Voice | The same. It goes with the next thing you say |
| Terminal | Drag the file in or type its path. `Ctrl+V` attaches a copied image; use `Alt+V` if your terminal keeps `Ctrl+V` for itself |

Each file shows as a tile above the text box, with an **x** to remove it. You can send
files with no text. In the terminal, `/detach` removes the ones waiting to be sent.

On Linux, pasting an image in the terminal needs `wl-paste` or `xclip`.

## What each model takes

| | Image | PDF | Audio | Video |
|---|---|---|---|---|
| Gemini | Yes | Yes | Yes | Yes |
| Claude | Yes | Yes | No | No |
| Others | As the provider says. If it doesn't say, text only | | | |

If the chosen model can't take a file, its tile says so and Send stays off until you
remove it or choose a model that can. For a model YUYUTSAVA has no information about,
say it yourself in `models.toml`: `accepts = ["image", "pdf"]`
([every setting](../reference/models-config.md)).

## Large files

Your file is kept as it is. When it is too big for the model, a smaller copy is sent:

- a photo becomes at most 2000 pixels on its longer side
- a video becomes 480p at one picture a second, with its sound
- audio becomes small mono audio

A file is refused, with the reason on its tile, when it is over 2 GB, empty, damaged,
of a type no model reads, past 20 images in one message, or too long for the space
left in the chat. Word, Excel and PowerPoint files can't be attached.

## When YUYUTSAVA opens a file

Ask it to look at a file by its path, or let it check a screenshot it made. It asks
for permission as it does for any other file, except one you attached to that chat.

## Cost and storage

- A file is saved once, however long the chat gets, and attaching it again adds no
  second copy.
- Video, audio and PDFs are sent to the model only while it answers the message they
  came with. For a later question it opens the file again.
- Images are sent with each message, up to the newest 20 in the chat.
- Measured on Gemini: an image is about 1,100 tokens, a minute of video about 6,300
  and a minute of audio about 1,500.
- A file is deleted with the last chat that uses it. One you never send goes after a
  day.

What you attach is sent to the chosen model's provider, as your text is.
