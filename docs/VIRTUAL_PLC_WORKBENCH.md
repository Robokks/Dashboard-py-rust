# Separate virtual PLC test workbench

The virtual PLC is a separate Python/Tk desktop process, not a dashboard tool. It binds only to 127.0.0.1. It implements binary SLMP 3E batch read/write (0401/1401) for Q-compatible D words and M bits. It is not a complete Mitsubishi CPU or ladder interpreter.

## Start
1. From the repository root: python -m pip install -r desktop/requirements.txt
2. Start the virtual PLC: python -m virtual_plc (or Run_Virtual_PLC.bat).
3. In Dashboard Tag Config, export the SLMP map. Save and apply it while still in internal simulation mode. Import the same XLSX into the virtual PLC before starting its server.
4. Start server at 127.0.0.1:5000.
5. Dashboard → Tag Config → PLC communication → Separate Virtual PLC (SLMP TCP), protocol SLMP, IP 127.0.0.1, port 5000. Save and restart the dashboard. No EXE build required.
6. In virtual mode the old dashboard Simulator icon is hidden and its control routes reject actions. The dashboard uses SLMP for actual read and write traffic; the Rust process is not started. The dashboard still supports its old internal simulator for legacy tests.

## Qualification sequence
- Edit mapped Telegram and AI/AO values; toggle DI/DO. Verify Dashboard, I/O and live Telegram.
- Start sequence; request barcode (1). Enter barcode in dashboard, verify recipe/serial/part/model/ACK registers on PC writes and Recipe tabs.
- Request timestamp (2), verify master record and timestamp/ACK. Request report (6), verify database/report/ACK. Stop sequence, verify log closure.
- Set popup ID and interlock ID; inject fault (index 0–49); clear faults. Verify status priority and fault window.
- Monitor PC heartbeat on PC writes tab: 0..1000 then 0.
- Disconnect SLMP or inject response delay/end-code; verify communication-disconnected, stale I/O and inhibited writes.
- Validate user visibility and denied URLs with an operator account.
- Demo requires canonical D1600[200] and D1500[50] faults. Actual hardware addresses, S7, ladder execution, deterministic timing and production commissioning are out of scope. Protocol writes are non-atomic, no automatic adapter write retry.
