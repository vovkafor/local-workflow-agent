"""Three real Ollama load/generate/unload trials; no overlapping counters added."""

import json
import platform
import time
from pathlib import Path

import psutil

from workflow_agent.models import request_json


def snapshot(phase):
    ps = request_json("http://127.0.0.1:11434/api/ps")
    processes = []
    for p in psutil.process_iter(["pid", "name", "memory_info"]):
        try:
            if "ollama" in (p.info["name"] or "").lower():
                processes.append({"pid": p.pid, "name": p.info["name"], "rss_bytes": p.info["memory_info"].rss})
        except (psutil.AccessDenied, psutil.NoSuchProcess):
            continue
    return {"phase": phase, "time": time.time(), "loaded_models": ps["models"], "processes": processes}


def main():
    base = "http://127.0.0.1:11434"
    model = "qwen2.5:1.5b"
    trials = []
    for i in range(3):
        request_json(base+"/api/generate", {"model":model,"keep_alive":0,"stream":False})
        samples = [snapshot("idle")]
        started = time.perf_counter()
        request_json(base+"/api/generate", {"model":model,"prompt":"Return only the word READY.","stream":False,"keep_alive":"2m","options":{"num_predict":8,"temperature":0}})
        seconds = time.perf_counter()-started
        samples.append(snapshot("loaded_after_generation"))
        request_json(base+"/api/generate", {"model":model,"keep_alive":0,"stream":False})
        for _ in range(50):
            sample = snapshot("after_unload")
            if not sample["loaded_models"]:
                break
            time.sleep(.1)
        samples.append(sample)
        trials.append({"trial":i,"load_and_generate_seconds":seconds,"samples":samples})
    result = {"mode":"live-local-ollama", "model":model,"hardware":platform.platform(),"physical_memory_bytes":psutil.virtual_memory().total,
        "method":"Phase snapshots. Ollama /api/ps residency and process RSS are separate, overlapping counters; not a continuous peak measurement.",
        "trials":trials}
    Path("reports").mkdir(exist_ok=True)
    Path("reports/memory.json").write_text(json.dumps(result,indent=2)+"\n")
    width,height=760,270
    points=[]
    values=[]
    for trial in trials:
        for sample in trial["samples"]:
            values.append(sum(m.get("size_vram",0) for m in sample["loaded_models"])/1024**3)
    maximum=max(values+[1])
    for i,value in enumerate(values):
        points.append(f'{60+i*80},{210-value/maximum*145:.1f}')
    labels=''.join(f'<text x="{60+i*80}" y="235" text-anchor="middle">{["Idle","Loaded","Unloaded"][i%3]}</text>' for i in range(len(values)))
    svg=f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}"><rect width="100%" height="100%" fill="#f5f7f9"/><g font-family="sans-serif" fill="#182c3b" font-size="12"><text x="30" y="30" font-size="17">Ollama reported device residency · three trials</text><text x="30" y="53">Peak observed phase: {maximum:.2f} GiB. Apple unified memory; not additional to RSS.</text>{labels}</g><path d="M60 210H710" stroke="#cfd9df"/><polyline points="{" ".join(points)}" fill="none" stroke="#096f65" stroke-width="3"/></svg>'
    Path("reports/memory.svg").write_text(svg)
    print("reports/memory.json; reports/memory.svg")


if __name__ == "__main__":
    main()
