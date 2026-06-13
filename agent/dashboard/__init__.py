"""KubeSentinel live dashboard — FastAPI router, run store, and demo orchestration.

Served by the existing webhook FastAPI app at ``/dashboard`` (static UI) and
``/api`` (JSON + Server-Sent Events). Fully demoable offline via the scripted
reasoning model and scripted retriever; switches to live components when
credentials are configured.
"""
