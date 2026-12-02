# Tasker integration test record

The user reports that the Acadia steering-wheel button invokes Gemini. JARVIS steering-wheel activation remains unverified.

## Local adapter checks

Run python -m unittest test_tasker_chat in this directory with Flask and requests installed. The tests inject a fake local model. They cover authorization, two turns sharing history, spoken stop and stale-session rejection.

Observed in the development workspace: the unittest passed with a mocked model. Windows, live Ollama and the Galaxy were not exercised.

The generated Tasker XML parsed successfully and its loop target was checked. The two-turn model mock received the Jarvis style instruction. Actual Tasker import, speech playback and humour quality on the chosen model still need device checks.

## Parked acceptance on Galaxy S25

- [ ] Start with the manual Tasker task. Say “Remember the number 42.” After hearing the reply, wait ten seconds and ask “What number did I give you?” Check for 42 without another press.
- [ ] Repeat using the steering-wheel button. Record which app actually gets the microphone and where the reply plays.
- [ ] Verify mute releases capture immediately, including during playback. Repeat with Bluetooth disconnect. Reconnect and check that capture starts only on a fresh activation.
- [ ] Disconnect Cortex during a turn. Confirm the phone exits cleanly.
- [ ] Before enabling any voice-authenticated functionality, separately test enrolled and unfamiliar voices and device unlock. This chat adapter does not authenticate speakers.

## Rollback

Stop the adapter, disable its private route if one was separately enabled, and disable the duplicate Tasker profile. Restore the original Gemini profile. No installer or startup change is part of this patch.
