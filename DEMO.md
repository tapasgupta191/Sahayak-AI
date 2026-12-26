# Two-minute demo

Use a fresh local demo calendar and fictional details. Keep the terminal, return code and any private data out of screenshots.

1. Open Start text.cmd or Start Sahayak.cmd. For voice, click Start voice call.
2. Say “My name is Naina Sharma from Delhi”, then “Honda Jazz”. Correct any transcription in the on-screen fields. Confirm the profile with “Yes, it is right”.
3. Ask “Is tomorrow at 2:15 PM or 2:45 PM available?” Both results should appear. Availability checks leave the database unchanged.
4. Say “2:05 PM” and then “Take a slot for this time.” Check the date and time. Type the exact confirmation shown. Note the new token and private return code.
5. Ask “Move my booking to tomorrow at 4 PM”. Choose Discard. Show the original appointment in the side panel.
6. Say “Meri booking cancel mat karna, sirf price batao.” Check that no change is proposed. Finish with “No, thank you. Bye bye.”
7. Reopen the profile with the private code. Ask for booking history.

## Interview summary

I built a local Hindi and English car service assistant with browser audio over LiveKit, FastAPI and SQLite. I tested two Qwen models on the same 50 prompts. Qwen 3 got more intents right, but its median inference time was 1.21 seconds versus 0.51 seconds. Both proposed cancellation on a negated request. I retained the smaller model as an optional fallback and required a separate confirmation before writing to SQLite.

## Scope

This is a one-call local prototype. It has no phone carrier, dealership integration or production identity verification. I tested the interruption logic with simulated audio events. I would measure audible latency and echo behaviour on real devices before deployment.
