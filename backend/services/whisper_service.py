import os
import sys
import time
import json
import threading
from typing import Dict, Any, List, Optional
from sqlalchemy.orm import Session

# Adjust path for db imports
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from db.database import SessionLocal
from db.models import SessionLog, Campaign, Player
from services.keychain import resolve_campaign_api_key

def set_low_process_priority():
    """Sets the current thread/process to low priority so it runs quietly in the background without affecting system/gaming performance."""
    try:
        if sys.platform == "win32":
            import psutil
            p = psutil.Process(os.getpid())
            p.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
        else:
            os.nice(10)
    except Exception as e:
        print(f"[WhisperService] Priority adjustment note: {e}")

def filter_speaker_transcript(transcript: str, speaker_mappings: Dict[str, str], player_names: List[str]) -> str:
    """Filters out side chatter from users designated as IGNORE / Spectator and maps speaker handles to canonical character names."""
    if not speaker_mappings:
        return transcript
        
    lines = transcript.split("\n")
    filtered_lines = []
    
    for line in lines:
        if not line.strip():
            continue
            
        # Check if line contains a speaker handle e.g. "@Spectator: hello" or "[@Dave]: I attack"
        is_ignored = False
        for speaker_handle, mapped_name in speaker_mappings.items():
            if speaker_handle.lower() in line.lower():
                if mapped_name.upper() in ["IGNORE", "SPECTATOR", "DISCARD"]:
                    is_ignored = True
                    break
                else:
                    # Replace handle with actual character name
                    line = line.replace(speaker_handle, mapped_name)
                    
        if not is_ignored:
            filtered_lines.append(line)
            
    return "\n".join(filtered_lines)

def resolve_speaker_name(handle: str, speaker_mappings: Dict[str, str], player_names: List[str]) -> str:
    """Matches a speaker handle against speaker mappings, returning the character name, 'DM', 'IGNORE', or the handle."""
    if not handle:
        return "Unknown"
        
    clean_h = handle.strip().lower().lstrip("@")
    
    # 1. Direct match in speaker_mappings (case-insensitive, ignoring leading @)
    if speaker_mappings:
        for k, v in speaker_mappings.items():
            if k.strip().lower().lstrip("@") == clean_h:
                return v.strip()
            
    # 2. Check if clean_h matches any Player character_name or discord_handle directly
    for p_name in player_names:
        if p_name.strip().lower() == clean_h:
            return p_name.strip()
            
    return f"@{clean_h}"

def unpack_and_parse_craig_zip(zip_path: str, extract_to_dir: str) -> List[Dict[str, Any]]:
    """Unpacks a Craig multi-track zip archive and parses individual speaker tracks and usernames."""
    import zipfile
    import re
    os.makedirs(extract_to_dir, exist_ok=True)
    with zipfile.ZipFile(zip_path, 'r') as z:
        z.extractall(extract_to_dir)
        
    track_map = {}
    info_path = os.path.join(extract_to_dir, "info.txt")
    if os.path.exists(info_path):
        try:
            with open(info_path, "r", encoding="utf-8", errors="ignore") as f:
                content = f.read()
            tracks_section = False
            track_counter = 1
            for line in content.split("\n"):
                line_str = line.strip()
                if line_str.startswith("Tracks:"):
                    tracks_section = True
                    continue
                if tracks_section and line_str:
                    m = re.match(r"^\s*([^\(\)]+?)(?:#\d+)?\s*(?:\((\d+)\))?$", line_str)
                    if m:
                        raw_handle = m.group(1).strip()
                        user_id = m.group(2).strip() if m.group(2) else ""
                        track_map[track_counter] = {
                            "track_num": track_counter,
                            "handle": f"@{raw_handle.lstrip('@')}",
                            "raw_handle": raw_handle.lstrip('@'),
                            "user_id": user_id
                        }
                        track_counter += 1
        except Exception as e:
            print(f"[WhisperService] Craig info.txt parsing note: {e}")

    audio_extensions = (".aac", ".flac", ".wav", ".ogg", ".mp3", ".m4a")
    results = []
    
    for fname in os.listdir(extract_to_dir):
        ext = os.path.splitext(fname)[1].lower()
        if ext in audio_extensions:
            fpath = os.path.join(extract_to_dir, fname)
            m_num = re.match(r"^(\d+)[\-_](.+?)\.[a-zA-Z0-9]+$", fname)
            if m_num:
                t_num = int(m_num.group(1))
                name_part = m_num.group(2).strip()
                meta = track_map.get(t_num, {})
                handle = meta.get("handle") or f"@{name_part.lstrip('@')}"
                results.append({
                    "track_num": t_num,
                    "handle": handle,
                    "raw_handle": handle.lstrip("@"),
                    "user_id": meta.get("user_id", ""),
                    "file_path": fpath,
                    "filename": fname
                })
            else:
                base_name = os.path.splitext(fname)[0].strip()
                results.append({
                    "track_num": len(results) + 1,
                    "handle": f"@{base_name.lstrip('@')}",
                    "raw_handle": base_name.lstrip("@"),
                    "user_id": "",
                    "file_path": fpath,
                    "filename": fname
                })

    results.sort(key=lambda x: x["track_num"])
    return results

def _configure_cuda_dlls() -> None:
    """Registers local CUDA/cuBLAS DLL directories on Windows if available."""
    if sys.platform != "win32":
        return
    candidate_dirs = [
        os.path.join(sys.prefix, "Lib", "site-packages", "torch", "lib"),
        os.path.join(sys.prefix, "Lib", "site-packages", "nvidia", "cublas", "bin"),
        os.path.join(sys.prefix, "Lib", "site-packages", "nvidia", "cudnn", "bin"),
    ]
    for d in candidate_dirs:
        if os.path.isdir(d):
            if d not in os.environ.get("PATH", ""):
                os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
            try:
                os.add_dll_directory(d)
            except Exception:
                pass


def get_recommended_whisper_model(cuda_available: bool) -> str:
    """Returns the configured or hardware-appropriate Faster-Whisper model size."""
    override = (os.getenv("WHISPER_MODEL") or "").strip()
    if override:
        return override
    return "large-v3" if cuda_available else "small"


def _normalize_segment_text(text: str) -> str:
    """Extracts lowercase alphanumeric tokens from a segment for empty/duplicate detection."""
    import re
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


_KNOWN_WHISPER_SILENCE_ARTIFACTS = {
    "thank you for watching",
    "thanks for watching",
    "please subscribe",
    "subtitles by the amara org community",
    "subtitles by",
    "transcribed by",
}


def _is_hallucinated_or_empty_segment(text: str, no_speech_prob: float = 0.0) -> bool:
    """Returns True if a segment has no alphanumeric words (e.g. '...') or is a high-probability silence artifact."""
    norm = _normalize_segment_text(text)
    if not norm:
        return True
    if no_speech_prob > 0.85:
        return True
    if norm in _KNOWN_WHISPER_SILENCE_ARTIFACTS:
        return True
    return False


def run_async_whisper_transcription(session_log_id: str, audio_file_path: str, speaker_mappings: Dict[str, str], title_directive: str = None, recap_directive: str = None):
    """Background worker function executing high-precision, low-priority Whisper transcription."""
    def _worker():
        set_low_process_priority()
        db: Session = SessionLocal()
        try:
            log = db.query(SessionLog).filter_by(id=session_log_id).first()
            if not log:
                print(f"[WhisperService] Error: SessionLog {session_log_id} not found.")
                return
                
            campaign = db.query(Campaign).filter_by(id=log.campaign_id).first()
            players = db.query(Player).filter_by(campaign_id=log.campaign_id).all()
            player_names = [p.character_name for p in players if p.character_name]
            
            is_zip = audio_file_path.lower().endswith(".zip")
            print(f"[WhisperService] Starting Whisper processing (is_zip={is_zip}) for SessionLog {session_log_id}...")
            
            # Step 1: Initialize status
            log.transcription_status = "transcribing"
            log.transcription_progress = 10
            db.commit()
            
            raw_transcript = ""
            whisper_success = False
            
            try:
                _configure_cuda_dlls()
                from faster_whisper import WhisperModel
                model = None
                try:
                    import ctranslate2
                    if ctranslate2.get_cuda_device_count() > 0:
                        cuda_model_name = get_recommended_whisper_model(True)
                        print(f"[WhisperService] Attempting faster-whisper {cuda_model_name} on CUDA (int8_float16)...")
                        model = WhisperModel(cuda_model_name, device="cuda", compute_type="int8_float16")
                        print("[WhisperService] CUDA model initialized successfully.")
                except Exception as cuda_init_err:
                    print(f"[WhisperService] CUDA init unavailable ({cuda_init_err}), falling back to CPU...")
                    model = None

                if model is None:
                    cpu_threads = max(1, (os.cpu_count() or 4) - 2)
                    cpu_model_name = get_recommended_whisper_model(False)
                    print(f"[WhisperService] Running faster-whisper {cpu_model_name} on CPU (int8, cpu_threads={cpu_threads})...")
                    model = WhisperModel(cpu_model_name, device="cpu", compute_type="int8", cpu_threads=cpu_threads)
                
                log.transcription_progress = 20
                db.commit()
                
                vocab_prompt = f"D&D Campaign: {campaign.name}. Characters: {', '.join(player_names)}."
                hotwords_str = ", ".join(player_names) if player_names else None
                import subprocess
                import shutil
                ffmpeg_path = None
                try:
                    import imageio_ffmpeg
                    ffmpeg_path = imageio_ffmpeg.get_ffmpeg_exe()
                except Exception:
                    pass

                if not ffmpeg_path or not os.path.exists(ffmpeg_path):
                    backend_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
                    candidate = os.path.join(backend_root, "ffmpeg.exe")
                    if os.path.exists(candidate):
                        ffmpeg_path = candidate
                    else:
                        ffmpeg_path = shutil.which("ffmpeg") or os.path.join(os.getcwd(), "ffmpeg.exe")

                
                transcribe_kwargs: Dict[str, Any] = {
                    "beam_size": 5,
                    "best_of": 3,
                    "temperature": (0.0, 0.2, 0.4, 0.6, 0.8, 1.0),
                    "compression_ratio_threshold": 2.4,
                    "log_prob_threshold": -1.0,
                    "no_speech_threshold": 0.6,
                    "repetition_penalty": 1.1,
                    "no_repeat_ngram_size": 3,
                    "condition_on_previous_text": False,
                    "vad_filter": True,
                    "vad_parameters": {
                        "min_silence_duration_ms": 500,
                        "speech_pad_ms": 200,
                    },
                    "initial_prompt": vocab_prompt,
                }
                if hotwords_str:
                    transcribe_kwargs["hotwords"] = hotwords_str

                if is_zip:
                    temp_dir = os.path.join(os.path.dirname(audio_file_path), f"craig_{str(log.id)[:8]}_{int(time.time())}")
                    tracks = unpack_and_parse_craig_zip(audio_file_path, temp_dir)
                    print(f"[WhisperService] Craig zip unpacked: found {len(tracks)} speaker track(s).")
                    
                    active_tracks = []
                    for track in tracks:
                        mapped_speaker = resolve_speaker_name(track["handle"], speaker_mappings, player_names)
                        if mapped_speaker.upper() in ["IGNORE", "SPECTATOR", "DISCARD"]:
                            print(f"[WhisperService] Skipping ignored track {track['handle']}.")
                            continue
                        track["mapped_speaker"] = mapped_speaker
                        active_tracks.append(track)

                    all_segments = []
                    total_tracks = max(len(active_tracks), 1)
                    
                    for idx, track in enumerate(active_tracks):
                        mapped_speaker = track["mapped_speaker"]
                        print(f"[WhisperService] Track {track['track_num']} ({track['handle']}) -> '{mapped_speaker}'")
                        
                        track_wav = track["file_path"] + "_16k.wav"
                        if ffmpeg_path and os.path.exists(ffmpeg_path):
                            try:
                                subprocess.run([ffmpeg_path, "-y", "-i", track["file_path"], "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", track_wav], check=True, capture_output=True)
                                input_audio = track_wav
                            except Exception as ex:
                                print(f"[WhisperService] FFmpeg conversion failed for {track['filename']}: {ex}")
                                input_audio = track["file_path"]
                        else:
                            input_audio = track["file_path"]
                            
                        track_base_prog = 20 + int(65 * (idx / total_tracks))
                        track_span_prog = 65 / total_tracks
                        last_committed_prog = log.transcription_progress or 20

                        try:
                            segments, info = model.transcribe(input_audio, **transcribe_kwargs)
                            track_duration = max(getattr(info, "duration", 0.0) or 1.0, 1.0)
                            prev_norm = ""
                            consecutive_dup_count = 0
                            kept_count = 0
                            dropped_count = 0

                            for s in segments:
                                txt = (s.text or "").strip()
                                no_speech_p = getattr(s, "no_speech_prob", 0.0) or 0.0
                                if _is_hallucinated_or_empty_segment(txt, no_speech_p):
                                    dropped_count += 1
                                    continue

                                norm = _normalize_segment_text(txt)
                                if norm == prev_norm:
                                    consecutive_dup_count += 1
                                    if consecutive_dup_count >= 2:
                                        dropped_count += 1
                                        continue
                                else:
                                    prev_norm = norm
                                    consecutive_dup_count = 0

                                all_segments.append({
                                    "start": s.start,
                                    "end": s.end,
                                    "speaker": mapped_speaker,
                                    "text": txt
                                })
                                kept_count += 1

                                seg_ratio = min(max((s.end or 0.0) / track_duration, 0.0), 1.0)
                                current_prog = int(track_base_prog + track_span_prog * seg_ratio)
                                if current_prog > last_committed_prog:
                                    log.transcription_progress = min(current_prog, 85)
                                    db.commit()
                                    last_committed_prog = log.transcription_progress

                            print(f"[WhisperService] Track '{mapped_speaker}' finished: {kept_count} segments kept, {dropped_count} empty/duplicate segments dropped.")
                        except Exception as t_err:
                            print(f"[WhisperService] Error transcribing track {track['filename']}: {t_err}")

                        # Remove temporary 16k wav right after track finishes to save disk space
                        if os.path.exists(track_wav):
                            try:
                                os.remove(track_wav)
                            except Exception:
                                pass

                        track_prog = 20 + int(65 * ((idx + 1) / total_tracks))
                        log.transcription_progress = min(track_prog, 85)
                        db.commit()

                    # Clean up unpacked audio folder
                    shutil.rmtree(temp_dir, ignore_errors=True)

                    # Interleave segments chronologically
                    all_segments.sort(key=lambda s: s["start"])
                    lines = [f"[{s['speaker']}]: {s['text']}" for s in all_segments]
                    raw_transcript = "\n".join(lines)
                    whisper_success = bool(raw_transcript.strip())
                    
                else:
                    # Single audio file pathway
                    safe_wav_path = audio_file_path + ".wav"
                    if ffmpeg_path and os.path.exists(ffmpeg_path):
                        try:
                            subprocess.run([ffmpeg_path, "-y", "-i", audio_file_path, "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", safe_wav_path], check=True, capture_output=True)
                            target_audio = safe_wav_path
                        except Exception as e:
                            print(f"[WhisperService] FFmpeg fallback failed: {e}")
                            target_audio = audio_file_path
                    else:
                        target_audio = audio_file_path

                    segments, info = model.transcribe(target_audio, **transcribe_kwargs)
                    track_duration = max(getattr(info, "duration", 0.0) or 1.0, 1.0)
                    last_committed_prog = 20
                    prev_norm = ""
                    consecutive_dup_count = 0
                    transcript_parts = []

                    for segment in segments:
                        txt = (segment.text or "").strip()
                        no_speech_p = getattr(segment, "no_speech_prob", 0.0) or 0.0
                        if _is_hallucinated_or_empty_segment(txt, no_speech_p):
                            continue
                        norm = _normalize_segment_text(txt)
                        if norm == prev_norm:
                            consecutive_dup_count += 1
                            if consecutive_dup_count >= 2:
                                continue
                        else:
                            prev_norm = norm
                            consecutive_dup_count = 0
                        transcript_parts.append(txt)

                        seg_ratio = min(max((segment.end or 0.0) / track_duration, 0.0), 1.0)
                        current_prog = int(20 + 65 * seg_ratio)
                        if current_prog > last_committed_prog:
                            log.transcription_progress = min(current_prog, 85)
                            db.commit()
                            last_committed_prog = log.transcription_progress

                    if os.path.exists(safe_wav_path):
                        try:
                            os.remove(safe_wav_path)
                        except Exception:
                            pass

                    raw_transcript = " ".join(transcript_parts)
                    whisper_success = bool(raw_transcript.strip())

            except Exception as w_err:
                print(f"[WhisperService] Note: Whisper model failed or threw error: {w_err}.")
                whisper_success = False
                error_msg = str(w_err)

            if not whisper_success:
                err_detail = error_msg if 'error_msg' in locals() else "Audio transcription did not generate any text."
                log.transcription_status = "failed"
                log.transcription_progress = 0
                log.generated_recap = f"[Transcription Failed]: {err_detail}"
                db.commit()
                return


            # Step 2: Apply speaker-to-character filter (for single tracks; zip is already attributed)
            if is_zip:
                cleaned_transcript = raw_transcript
            else:
                cleaned_transcript = filter_speaker_transcript(raw_transcript, speaker_mappings, player_names)
            
            log.transcription_progress = 90
            db.commit()
            
            # Step 3: Run The Loremaster narrative recap generation
            from agents.gm_assistant import GMAssistantAgent
            from db.models import AgentDirective
            from routes.chat import compile_campaign_memory
            from services.prompt_compiler import compile_agent_system_prompt
            
            try:
                lore_info = compile_agent_system_prompt(str(log.campaign_id), "loremaster", db)
                sys_prompt = lore_info.get("compiled_prompt")
            except Exception:
                directive_entry = db.query(AgentDirective).filter_by(campaign_id=log.campaign_id, agent_name="loremaster").first()
                sys_prompt = directive_entry.system_prompt if directive_entry else None
            
            # Fetch context so Loremaster isn't blind, framing historical recaps strictly as name/lore reference
            campaign_context = compile_campaign_memory(log.campaign_id, db, agent_name="loremaster", user_prompt="")
            contextual_transcript = (
                f"--- BACKGROUND CAMPAIGN LORE & ENTITY REFERENCE (FOR CANONICAL NAME/SPELLING & CONTINUITY ONLY — DO NOT IMITATE HISTORICAL RECAP LENGTHS) ---\n"
                f"{campaign_context}\n\n"
                f"--- SESSION TRANSCRIPT ---\n"
                f"{cleaned_transcript}"
            )
            
            api_key = resolve_campaign_api_key(campaign)
            loremaster = GMAssistantAgent(system_prompt=sys_prompt, api_key=api_key)
            unified_dir = recap_directive or title_directive
            has_separate_title = bool(title_directive and recap_directive and title_directive != recap_directive)
            narrative_data = loremaster.generate_narrative_recap(
                contextual_transcript,
                title_directive=title_directive if has_separate_title else None,
                recap_directive=recap_directive,
                directive=unified_dir
            )
            recap_body = (narrative_data.get("recap") or cleaned_transcript).strip()
            suggested_titles = narrative_data.get("suggested_titles", [])
            chosen_title = suggested_titles[0].strip() if suggested_titles else ""
            if chosen_title and not recap_body.lower().startswith(f"session {log.session_number}".lower()):
                recap_text = f"Session {log.session_number}: {chosen_title}\n\n{recap_body}"
            else:
                recap_text = recap_body
            
            # Save detected intents to session log
            log.detected_intent = {
                "raw_transcript": cleaned_transcript,
                "recap_directive": unified_dir or "",
                "dramatic_arc_beats": narrative_data.get("dramatic_arc_beats", []),
                "omitted_minor_filler": narrative_data.get("omitted_minor_filler", []),
                "proposed_lore_updates": narrative_data.get("proposed_lore_updates", {}), 
                "ooc_filtered": narrative_data.get("ooc_filtered", True),
                "suggested_titles": suggested_titles,
                "chosen_title": chosen_title
            }
            
            # Step 4: Save final draft log
            log.generated_recap = recap_text
            log.is_draft = True
            log.transcription_status = "completed"
            log.transcription_progress = 100
            db.commit()

            try:
                from services.lore_reconciler import analyze_recap_for_lore_updates
                analyze_recap_for_lore_updates(str(log.campaign_id), str(log.session_number), recap_text, db)
            except Exception as lore_err:
                print(f"[WhisperService] Lore reconciliation note: {lore_err}")

            try:
                from routes.campaigns import sync_campaign_to_disk
                sync_campaign_to_disk(str(log.campaign_id), db)
            except Exception as sync_err:
                print(f"[WhisperService] Disk sync note: {sync_err}")

            print(f"[WhisperService] SUCCESS: Draft SessionLog {session_log_id} completed and ready for GM review!")
            
        except Exception as ex:
            print(f"[WhisperService] ERROR processing audio: {ex}")
            try:
                log = db.query(SessionLog).filter_by(id=session_log_id).first()
                if log:
                    log.transcription_status = "failed"
                    db.commit()
            except Exception:
                pass
        finally:
            db.close()
            
    thread = threading.Thread(target=_worker, daemon=True)
    thread.start()

