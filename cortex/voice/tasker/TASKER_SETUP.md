# Galaxy and Cortex voice session

Tasker belongs on the Galaxy S25. The current Acadia voice button opens Gemini. The exported Tasker profile and a parked car test are needed to determine whether the button can launch a different task. Keep the Gemini profile as a backup.

## Cortex

This optional chat-only Python adapter uses the local Ollama API. It has its own temporary conversation history and does not yet share the dashboard history, tools or sign-in. Use a downloaded local model. In a dedicated Python environment install Flask, requests and waitress. Set JARVIS_TASKER_MODEL to the exact installed model name and JARVIS_TASKER_TOKEN to a privately generated random secret of at least 32 ASCII characters. Run python tasker_chat.py from this directory. It listens on loopback port 8461. This is a new service port, not the address of the existing dashboard.

Phone use requires a separately approved private HTTPS route to the adapter, restricted to the intended Galaxy. Keep the token out of URLs, exported profiles, screenshots and logs. Configure it on the phone privately. Starting the adapter alone does not enable remote access.

## Tasker on the Galaxy

Duplicate the existing profile before editing. First run the new task manually while parked. Use Tasker HTTP Request actions with POST, JSON bodies, Content-Type application/json and Authorization Bearer followed by a space and the token in the Authorization header. Use JSON serialization for dictated text so quotes and newlines are escaped. Keep the server URL fixed. Disable simultaneous copies of the task.

1. POST /session once. Save the returned session field for the entire conversation.
2. Capture one utterance using Get Voice. Verify the chosen recognizer works offline before using private speech. A cancelled capture ends the task. A silence timeout may re-arm capture while the session is active.
3. POST /turn with session and text fields. Read reply aloud using Say and wait for playback to finish before listening again. On stopped=true, exit without rearming. On a network or recognition error, release the mic and report the failure. Do not retry a spoken turn automatically.
4. Have mute and the car Bluetooth disconnect exit task stop local capture and playback immediately, disable rearming, then POST /stop with the session field if connected. End the session on loss of connectivity.
5. Once the manual task works, inspect the existing trigger and connect a duplicate to this task only if the phone actually delivers the button event. A Gemini launch alone does not establish that.

The REST adapter handles conversation turns. Phone microphone capture, routing through the car, speaker verification and phone unlock for privileged actions require separate device work. This adapter exposes chat only.
