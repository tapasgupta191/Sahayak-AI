# Sahayak | Honda service desk

Local Windows application for one operator and one voice caller at a time. You can use different customer profiles across calls. This is a standalone demonstration with its own calendar. It does not send orders to Honda or contact a dealership.

## Quick start

Run from the repository root. The app starts with an empty local database. Earlier experiments are in [prototypes](prototypes/). Run one copy at a time.

- Double-click **Start Sahayak.cmd** for English, **Start Hindi.cmd** for Hindi replies or **Start text.cmd** for a keyboard demo without LiveKit or voice models.
- Open http://127.0.0.1:8000 if the browser does not open. Allow microphone access for voice. End the call before switching to text. Stop the server with Ctrl+C.
- For a fresh Python 3.11+ environment, activate it and run `python -m pip install -r requirements.txt` from this directory. Dependencies are unpinned. The Windows launcher reuses an active local LiveKit development server or starts %USERPROFILE%/livekit/livekit-server.exe. Browser voice loads the LiveKit JS SDK from jsDelivr. The first voice run needs downloads for Swift and Piper. Qwen 2.5 3B through local Ollama is optional, only for ambiguous service-related inputs in voice mode. No Qwen 3 installation is needed.
- For a quick walkthrough see [DEMO.md](DEMO.md). For measured results see [evaluation/results.md](evaluation/results.md).

## Design

The browser gets a short-lived access token from FastAPI and sends its microphone track through LiveKit. Python detects speech and starts a tentative Swift transcription during pauses. If speech resumes the provisional result is ignored. Reception collects a name and vehicle. The service layer routes requests, parses dates and checks the local SQLite calendar. Piper synthesizes the response for the browser.

| File | Responsibility |
| --- | --- |
| sahayak.py, access.py, index.html | FastAPI, LiveKit, session handling and browser controls |
| audio.py, playback.py | Speech detection, recognition, speech synthesis, interruption detection and timing |
| reception.py, when.py | Profile dialogue, vehicle catalogue and date/time parsing |
| service.py | Intent rules, optional model fallback, previews and transactional booking tools |

## Optional live interruption

Use a headset and run `python start.py --interrupt` to try speaking during ordinary replies. Eight voiced 20 ms frames in a ten-frame window trigger playback cancellation. Up to 500 ms of recent microphone audio is retained for the next turn. Echo and background voices can trigger false stops. This experiment does not interrupt model computation, booking reviews or sign-off. Standard mode waits for playback to finish. Headset behaviour needs live validation.

## Timing and verification

Voice mode appends per-turn seconds to turns.csv and prints median and p95 per call. The total measures the interval from the last voiced frame received by the agent to the first nonquiet audio frame queued for output. It excludes remaining network and speaker buffering. Manual selections and replies stopped before the first frame are omitted. The CSV contains durations only.

Run `python sahayak.py --test` for automated checks. These include temporary SQLite transactions, simulated speech and interruptions, date parsing, multiple explicit AM/PM options on one date, confirmations and HTTP requests. A passing suite does not establish live accuracy.

## New customer

- Give your name, then the Honda car model. Say Honda followed by the model or select the model while Listening. Only catalogue entries are accepted. Add missing Honda cars to MODELS in reception.py and restart. The list is a local configuration, not an official catalogue. It cannot verify a vehicle or VIN. Use one vehicle per profile.
- Say “wrong name” or “wrong model” to correct the readback before saying yes. You can type your details and say yes in text before starting a voice call if pronunciation is difficult. An unfinished text request does not transfer to voice.
- Try “Book a service day after tomorrow at 11 AM”. Confirming your name does not create a booking. Review the correct name, model, date and time. Type the displayed phrase within 60 seconds, or discard. A token identifies the appointment.
- Save the private return code from the right panel before ending the session. Keep it private. The code gives access to the history for that profile. End the call, then click New customer to clear the transcript before handing over the screen. Do not share terminal output containing customer details.

## Returning customer

Enter the private code in Returning customer and click Open before starting voice or text. Try “Show my booking history”, “Move token 1 to Monday at 4 PM” or “Cancel token 1”, using your actual number. The code persists across app restarts. A name, a model or a booking number alone cannot reopen a profile. A new profile with the same details has its own history.

For bookings created in the previous single-profile version, close the app and run `python legacy.py` inside Sahayak on the operator's own laptop. It groups previously unassigned records by their original name and car, preserves their tokens, and prints the private return codes for ALL profiles. This also works for lost codes. Only the trusted local operator should run this. Never share the report. Existing slots remain reserved even before recovery.

## Limits and checks

- Service hours use the PC clock, daily from 9 AM until 6 PM. Exact start times are unique. There is no technician schedule, duration calculation, holiday list, official pricing, phone verification or SMS. History tracks appointment actions, not workshop repair reports.
- The local database holds names, vehicles, schedules, private codes and booking events in plain text. Protect the laptop and backups. Local development credentials, a shared LiveKit room and browser access are intended for a trusted laptop only. Do not expose these servers publicly or use real customer data for a demo.
- English and Roman Hinglish inputs work best. Speech recognition can mishear names or dates. The desk uses conversation rules and optional Qwen fallback. Never approve an incorrect preview.
- Run `python sahayak.py --test` for temporary SQLite, web, dialogue and simulated voice checks. The suite does not operate the microphone, Chrome, LiveKit or real speech models.

## Model recognition update

An unclear short answer during the model question can trigger a second Swift decode of the same recording with 200 ms of added silence and different decoding settings. It may add latency. The assistant reads proposed details back before booking. Say “wrong model” or use the on-screen selector before saying yes. A name alone never opens history.

If an earlier version saved a misheard model, stop the app, back up sahayak.sqlite3 and run python correct_model.py inside the Sahayak folder. Enter your private code, booking number and correct model. This changes the car for every token in that vehicle profile. Review the list before approving. It does not change appointments, booking numbers or the private code. The operator can recover lost codes with legacy.py in private.
