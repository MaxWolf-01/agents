<tools>

The Read tool reads a whole file in one call with `allow_large: true`.

Chrome extension (live browser driving) is off by default, for context cost, and cannot be turned on mid-session: when a task would genuinely benefit from it (interaction-heavy UI testing, or driving a running app to debug it), say so and ask max to resume the session with `--chrome`. For static renders, stick with the headless-chromium screenshot loop.

</tools>
