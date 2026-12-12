INDOMITUS COMPUTE WORKER - DAVID'S TRUST CARD
1. Double-click LAUNCH-WORKER-PANEL.bat to open the Control Panel. It updates itself first (keeps backups, offline is fine).
2. OFF (Gaming Mode): stops the worker instantly - 100% of your GPU and PC are yours.
3. 50% Low-Effort Mode: runs quietly in the background (below-normal priority) and auto-pauses at 75C.
4. 100% Full Power (Away Mode): maximum compute while you are away or asleep; auto-pauses at 80C.
5. Thermal Guard: if the GPU hits 75C (50%) or 80C (100%) it stops automatically and waits until below 65C.
6. No AI models are stored on your PC: they stream into RAM/VRAM only while the worker is on. Small log/update files stay in this folder.
7. Network protection: Windows asks ONCE for permission to add a firewall rule (click Yes). Only your home network and Tailscale can connect, on ports 50052-50054. The worker will not start without it.
8. It cannot see your screen, browser, games or personal folders. It only does GPU maths for the AI model.
9. Need your PC back right now? Click OFF, close the panel, or run stop-david-worker.bat.
