import os, json, uuid, time, sqlite3, shutil, subprocess, zipfile
from pathlib import Path
from typing import Literal
import requests
from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.responses import HTMLResponse, FileResponse
from pydantic import BaseModel, Field

ROOT=Path(__file__).resolve().parent
DATA=Path(os.getenv("ANIMALS_DATA","/app/animals-data")); DATA.mkdir(parents=True,exist_ok=True)
DB=DATA/"animals.sqlite3"; OUT=DATA/"outputs"; OUT.mkdir(exist_ok=True)
OLLAMA=os.getenv("OLLAMA_URL","http://ollama:11434").rstrip("/")
MODEL=os.getenv("OLLAMA_MODEL","llama3.2")
COMFY=os.getenv("COMFYUI_URL","").rstrip("/")
WORKFLOW=Path(os.getenv("COMFYUI_WORKFLOW_FILE","/app/funny_animals/workflow_api.json"))
PROMPT_NODE=os.getenv("COMFYUI_PROMPT_NODE_ID","")
app=FastAPI(title="Awais Labs Funny Animals Studio",version="0.1.0")

class Generate(BaseModel):
    animal:str=Field(default="cat",min_length=2,max_length=40)
    situation:str=Field(default="gets caught stealing a snack",min_length=5,max_length=240)
    style:Literal["3D cartoon","cinematic realistic","cute animation"]="3D cartoon"
    language:str="English"

def db():
    c=sqlite3.connect(DB); c.row_factory=sqlite3.Row
    c.execute("CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,status TEXT,animal TEXT,situation TEXT,title TEXT,script TEXT,prompt TEXT,video TEXT,checks TEXT,error TEXT,created_at TEXT DEFAULT CURRENT_TIMESTAMP)")
    c.commit(); return c

def ai(prompt):
    r=requests.post(OLLAMA+"/api/generate",json={"model":MODEL,"prompt":prompt,"stream":False},timeout=240); r.raise_for_status()
    return r.json()["response"].strip()

def make_concept(r):
    prompt=f"""Create one original, family-friendly funny animal short for {r.animal} in this situation: {r.situation}. Visual style: {r.style}. Language: {r.language}.
Return ONLY valid JSON with keys title, hook, scenes, voiceover, caption, hashtags, video_prompt.
scenes must be 3 to 5 short visual beats. video_prompt must describe one coherent vertical 9:16 clip, clear physical comedy, expressive animal acting, no text/logos/watermarks, safe non-harmful humor."""
    raw=ai(prompt)
    try:
        data=json.loads(raw[raw.find("{"):raw.rfind("}")+1])
        if not data.get("video_prompt") or not data.get("title"): raise ValueError("missing fields")
        return data
    except Exception as e: raise RuntimeError("Ollama did not return the required JSON. Retry with a simpler prompt.") from e

def comfy_generate(prompt, folder):
    if not COMFY or not WORKFLOW.exists() or not PROMPT_NODE:
        raise RuntimeError("AI video generation is not configured. Set COMFYUI_URL, COMFYUI_WORKFLOW_FILE and COMFYUI_PROMPT_NODE_ID, then mount a ComfyUI API workflow JSON.")
    workflow=json.loads(WORKFLOW.read_text())
    if PROMPT_NODE not in workflow: raise RuntimeError(f"Prompt node {PROMPT_NODE} was not found in workflow JSON.")
    workflow[PROMPT_NODE].setdefault("inputs",{})["text"]=prompt
    submitted=requests.post(COMFY+"/prompt",json={"prompt":workflow},timeout=60); submitted.raise_for_status()
    pid=submitted.json()["prompt_id"]
    for _ in range(900):
        time.sleep(2)
        h=requests.get(COMFY+"/history/"+pid,timeout=20); h.raise_for_status()
        item=h.json().get(pid,{})
        outputs=item.get("outputs",{})
        for node in outputs.values():
            for key in ("videos","gifs"):
                for f in node.get(key,[]):
                    name=f.get("filename")
                    if name:
                        v=requests.get(COMFY+"/view",params={"filename":name,"subfolder":f.get("subfolder",""),"type":f.get("type","output")},timeout=120)
                        v.raise_for_status(); dest=folder/"source.mp4"; dest.write_bytes(v.content); return dest
        if item.get("status",{}).get("status_str")=="error": raise RuntimeError("ComfyUI workflow failed; inspect ComfyUI logs.")
    raise TimeoutError("ComfyUI generation timed out after 30 minutes.")

def render_vertical(src,dest):
    ff=shutil.which("ffmpeg")
    if not ff: raise RuntimeError("FFmpeg is missing.")
    cmd=[ff,"-y","-i",str(src),"-vf","scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30,setsar=1","-c:v","libx264","-preset","veryfast","-crf","23","-pix_fmt","yuv420p","-c:a","aac","-b:a","128k","-movflags","+faststart",str(dest)]
    subprocess.run(cmd,check=True,capture_output=True,text=True)
    p=subprocess.run([ff,"-i",str(dest)],capture_output=True,text=True)
    info=p.stderr; checks={"file_exists":dest.exists(),"size_bytes":dest.stat().st_size if dest.exists() else 0,"vertical_9_16":"1080x1920" in info,"mp4":dest.suffix==".mp4"}
    checks["passed"]=checks["file_exists"] and checks["size_bytes"]>10000
    return checks

def worker(jid,req):
    c=db()
    try:
        c.execute("UPDATE jobs SET status='writing' WHERE id=?",(jid,)); c.commit()
        idea=make_concept(req)
        c.execute("UPDATE jobs SET status='generating',title=?,script=?,prompt=? WHERE id=?",(idea["title"],idea["voiceover"],idea["video_prompt"],jid)); c.commit()
        folder=OUT/jid; folder.mkdir(exist_ok=True)
        source=comfy_generate(idea["video_prompt"],folder)
        final=folder/"video.mp4"; checks=render_vertical(source,final)
        (folder/"metadata.json").write_text(json.dumps(idea,ensure_ascii=False,indent=2))
        c.execute("UPDATE jobs SET status=?,video=?,checks=? WHERE id=?",( "quality_passed" if checks["passed"] else "quality_failed",str(final),json.dumps(checks),jid)); c.commit()
    except Exception as e:
        c.execute("UPDATE jobs SET status='failed',error=? WHERE id=?",(str(e),jid)); c.commit()
    finally: c.close()

@app.get("/",response_class=HTMLResponse)
def home(): return (ROOT/"index.html").read_text()
@app.get("/api/health")
def health(): return {"status":"ok","product":"Funny Animals AI Studio","version":"0.1.0","ollama_configured":bool(OLLAMA),"comfyui_configured":bool(COMFY and WORKFLOW.exists() and PROMPT_NODE)}
@app.post("/api/generate")
def generate(r:Generate,bg:BackgroundTasks):
    jid=uuid.uuid4().hex[:12]; c=db()
    c.execute("INSERT INTO jobs(id,status,animal,situation) VALUES(?,?,?,?)",(jid,"queued",r.animal,r.situation)); c.commit(); c.close()
    bg.add_task(worker,jid,r)
    return {"job_id":jid,"status":"queued","message":"Concept, AI video generation and quality check queued."}
@app.get("/api/jobs")
def jobs():
    c=db(); rows=c.execute("SELECT id,status,animal,situation,title,video,checks,error,created_at FROM jobs ORDER BY created_at DESC LIMIT 50").fetchall(); c.close()
    return [dict(x,checks=json.loads(x["checks"]) if x["checks"] else None) for x in rows]
@app.get("/api/jobs/{jid}")
def job(jid:str):
    c=db(); row=c.execute("SELECT * FROM jobs WHERE id=?",(jid,)).fetchone(); c.close()
    if not row: raise HTTPException(404,"Job not found")
    d=dict(row); d["checks"]=json.loads(d["checks"]) if d["checks"] else None; return d
@app.get("/api/export/{jid}")
def export(jid:str):
    c=db(); row=c.execute("SELECT * FROM jobs WHERE id=?",(jid,)).fetchone(); c.close()
    if not row or row["status"]!="quality_passed": raise HTTPException(409,"Only quality-passed jobs can be exported.")
    folder=OUT/jid; bundle=folder/"platform_bundle.zip"
    with zipfile.ZipFile(bundle,"w",zipfile.ZIP_DEFLATED) as z:
        z.write(row["video"],"video.mp4")
        z.write(folder/"metadata.json","metadata.json")
    return FileResponse(bundle,filename=f"funny-animal-{jid}.zip")
