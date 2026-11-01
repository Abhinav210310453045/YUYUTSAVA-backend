# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Both everyday people and technical people must be able to use the desktop app.

- **Everyday people** have no technical background and use it as a personal assistant. Every screen has to make sense to them on first sight, in plain words.
- **Technical people** want the detail too: logs, model settings, what the agent actually did.

The two are served by layering, not by two modes. The default view is plain. Technical detail is always available, one click away, and never in the way.

## Product Purpose

YUYUTSAVA is an AI agent that runs on the user's own computer, or on a company's own server for a whole team. People talk to it by chat or voice, and it works on their files with their tools. It keeps working in the background, remembers them, and leaves behind things they can open again.

Success is someone with no technical background opening the app, understanding what to do, and getting real work done without help.

## Positioning

- **Runs on your computer.** Local-first: the user's files, tools and data stay on their machine.
- **Or on your company's server.** A major selling point: the backend can be deployed on any company's server, the desktop app connects to it, and many users share it. The company keeps its data on its own infrastructure.
- **Remembers you.** It carries what it knows about the user across chat, voice and TODOs.
- **Works while you're away.** It runs background tasks and watches files and events without being asked.
- **Your choice of model.** Any provider or a local model, switched per chat.

## Operating Context

- A desktop app on macOS and Windows, with Linux expected to work. It keeps a daemon running and shows a voice overlay above other windows.
- People move between chat, voice, an inbox of questions the agent is waiting on, a list of TODOs, a history of conversations, and a library of artifacts the agent has made.
- Several things happen at once: a background task can run for one chat while the user works in another, and each needs to stay visible without interrupting.
- The same agent is also used from a terminal CLI, which shares sessions with the app.
- Two ways to run: everything on one computer, or the desktop app connected to a shared company server. The server may be remote, so the backend's machine is not always the user's machine.

## Capabilities and Constraints

- Frameless Electron window, minimum size 900×600. React 18 with plain JSX and Vite. The content security policy is `default-src 'self'`, so fonts and scripts must be bundled.
- A daemon on the user's machine serves the app over HTTP, SSE and WebSocket. It can be stopped, restarted or still starting, and the app has to say so plainly.
- Chat messages carry text only for now. File attachments in chat are planned, and the button exists before the backend does.
- Thinking shows as one line with its token count, and a click opens the text, on any provider that returns it. Claude and Gemini return summaries, not raw thoughts, some models cannot fully stop thinking, and a count marked ≈ is an estimate.
- Some model costs are unknown. An unpriced model is unknown, never free.
- **Plan mode, not built yet.** The word Plan is kept for it, so the agent's list of steps shows as STEPS.
- **Company server, not built yet.** The backend can listen on a network behind one shared bearer token. The desktop app only connects to `127.0.0.1` and sends no token, and no data is separated per user. Screens must not claim this works until it does, and must not assume the backend runs on the user's machine.

## Brand Commitments

- Name: YUYUTSAVA, written in capitals.
- Binding from the owner: black and white only, black background with white bold words, no neon. Exactly two colours per theme, and they must stay configurable so pairs can be mixed and matched.
- Binding from the owner: every button has a keycap tile look, straight sides with a heavier bottom lip.
- Binding from the owner: no AI-star logo or icon anywhere. The model control shows the model's name.

## Evidence on Hand

- Real product data from the app's own API: sessions, todos, artifacts, usage, models.
- There are no customers, testimonials, press or benchmarks. None may be invented.

## Product Principles

1. **Plain first.** Say what is happening in words a newcomer understands. Never show an internal word without explaining it.
2. **Decide, don't ask.** Never ask the user something the app can work out itself.
3. **Never look frozen.** If the agent is working, show that it is working. If something failed, say what failed and what to do.
4. **Detail on demand.** Everything a technical user needs stays reachable, behind one click.
5. **The user stays in charge.** Local, visible, interruptible: they can see what is running and stop it.

## Accessibility & Inclusion

All text reaches 4.5:1 contrast on its surface, on every colour pair, including custom ones. Everything works from the keyboard with a visible focus state. All motion honours reduced-motion. State is never carried by colour alone, which the two-colour rule already requires.
