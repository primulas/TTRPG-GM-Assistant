import os
import time
import uuid
import threading
import asyncio
from typing import Dict, Any, Optional, List

HAS_PYDUB = False
AudioSegment = None  # type: ignore
try:
    from pydub import AudioSegment
    HAS_PYDUB = True
except ImportError:
    HAS_PYDUB = False

from services.app_paths import get_app_paths
_uploads_dir = get_app_paths().uploads_dir
recordings_dir = os.path.join(_uploads_dir, "recordings")
os.makedirs(recordings_dir, exist_ok=True)

import sys
import types
from dotenv import load_dotenv
load_dotenv()

# PyNaCl 1.6+ compatibility fix for discord.py voice client
if 'nacl.annotation' not in sys.modules:
    sys.modules['nacl.annotation'] = types.ModuleType('nacl.annotation')

HAS_DISCORD_PY = False
try:
    import discord
    from discord.ext import commands
    HAS_DISCORD_PY = True
    if not discord.opus.is_loaded():
        try:
            import pyogg
            pyogg_dir = os.path.dirname(pyogg.__file__)
            opus_path = os.path.join(pyogg_dir, "opus.dll")
            if os.path.exists(opus_path):
                discord.opus.load_opus(opus_path)
                print(f"[DiscordBotManager] Successfully loaded Opus library from '{opus_path}'.")
        except Exception as ex:
            print(f"[DiscordBotManager] Opus load warning: {ex}")
except ImportError:
    HAS_DISCORD_PY = False

class DiscordLiveBot:
    def __init__(self):
        self.bot = None
        self.loop = None
        self.thread = None
        self.voice_client = None
        self.is_ready = False
        self.last_error = None
        self.target_channel_id = None
        self._keepalive_task = None
        self.state_file = os.path.join(get_app_paths().uploads_dir, "discord_state.json")
        self._load_saved_state()

    def _load_saved_state(self):
        if os.path.exists(self.state_file):
            try:
                import json
                with open(self.state_file, "r") as f:
                    data = json.load(f)
                    self.target_channel_id = data.get("active_channel_id")
            except Exception:
                pass

    def _save_state(self, channel_id: Optional[str]):
        try:
            import json
            self.target_channel_id = channel_id
            with open(self.state_file, "w") as f:
                json.dump({"active_channel_id": channel_id}, f)
        except Exception:
            pass

    def _init_bot(self):
        if not HAS_DISCORD_PY:
            return
        intents = discord.Intents.default()
        intents.voice_states = True
        intents.guilds = True
        intents.members = True

        self.bot = commands.Bot(command_prefix="!", intents=intents)

        @self.bot.event
        async def on_ready():
            self.is_ready = True
            print(f"[DiscordLiveBot] Logged in as {self.bot.user} (ID: {self.bot.user.id})")
            if self.target_channel_id and (not self.voice_client or not self.voice_client.is_connected()):
                print(f"[DiscordLiveBot] Auto-reconnecting saved voice channel '{self.target_channel_id}'...")
                asyncio.create_task(self._do_connect(self.target_channel_id))

        @self.bot.event
        async def on_voice_state_update(member, before, after):
            if member == self.bot.user:
                if after.channel is None and self.target_channel_id:
                    print("[DiscordLiveBot] Disconnected from voice channel unexpectedly. Auto-reconnecting in 3s...")
                    await asyncio.sleep(3.0)
                    if self.target_channel_id:
                        await self._do_connect(self.target_channel_id)

    async def _do_connect(self, channel_id_str: str) -> Dict[str, Any]:
        try:
            channel_id = int(channel_id_str)
            channel = self.bot.get_channel(channel_id)
            if not channel:
                channel = await self.bot.fetch_channel(channel_id)

            if not isinstance(channel, (discord.VoiceChannel, discord.StageChannel)):
                return {"success": False, "message": f"Channel '{channel_id}' is not a voice channel."}

            print(f"[DiscordLiveBot] Connecting voice client to channel '{channel.name}' (ID: {channel_id})...")
            guild_id = channel.guild.id
            existing_vc = discord.utils.get(self.bot.voice_clients, guild__id=guild_id)
            
            if existing_vc and existing_vc.is_connected():
                self.voice_client = existing_vc
                if self.voice_client.channel.id != channel_id:
                    await self.voice_client.move_to(channel)
            else:
                self.voice_client = await channel.connect(timeout=30.0, reconnect=True)

            self._save_state(str(channel_id))

            # Keepalive task disabled - Pycord handles voice websocket heartbeats natively

            members = []
            for m in channel.members:
                if not m.bot:
                    if m.display_name and m.display_name.lower() != m.name.lower():
                        members.append(f"{m.name} ({m.display_name})")
                    else:
                        members.append(m.name)
            return {
                "success": True,
                "message": f"Discord Bot successfully joined voice channel '{channel.name}'.",
                "channel_name": channel.name,
                "connected_users": members
            }
        except Exception as ex:
            err_str = str(ex)
            if "Already connected" in err_str:
                return {"success": True, "message": "Successfully connected to voice channel.", "connected_users": []}
            import traceback
            traceback.print_exc()
            return {"success": False, "message": f"Failed to connect to voice channel: {err_str}"}

    async def _voice_keepalive(self):
        while True:
            await asyncio.sleep(3.0)
            if self.target_channel_id:
                if self.voice_client and self.voice_client.is_connected():
                    try:
                        # Send 20ms Opus silence frame (b'\xf8\xff\xfe') every 3 seconds to keep socket active
                        self.voice_client.send_audio_packet(b'\xf8\xff\xfe', encode=False)
                    except Exception as ex:
                        print(f"[DiscordLiveBot] Silence packet send warning: {ex}")
                else:
                    print(f"[DiscordLiveBot] Keepalive noticed voice client disconnected.")

    def start(self, token: str):
        if not HAS_DISCORD_PY or not token:
            return False
        if self.thread and self.thread.is_alive():
            return True

        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        self._init_bot()

        def _run():
            asyncio.set_event_loop(self.loop)
            try:
                self.loop.run_until_complete(self.bot.start(token))
            except Exception as e:
                self.last_error = str(e)
                print(f"[DiscordLiveBot] Login/Run error: {e}")

        self.thread = threading.Thread(target=_run, daemon=True)
        self.thread.start()
        return True

    def join_channel(self, channel_id_str: str) -> Dict[str, Any]:
        if not HAS_DISCORD_PY or not self.loop:
            return {"success": False, "message": "discord.py background loop not initialized."}

        try:
            channel_id = int(channel_id_str)
        except ValueError:
            return {"success": False, "message": f"Invalid Channel ID '{channel_id_str}' (must be digits)."}

        async def _async_join():
            for _ in range(25):
                if self.is_ready:
                    break
                await asyncio.sleep(0.2)

            if not self.is_ready:
                return {"success": False, "message": "Discord bot is connecting... please try again in a few seconds."}

            return await self._do_connect(channel_id_str)

        try:
            future = asyncio.run_coroutine_threadsafe(_async_join(), self.loop)
            return future.result(timeout=30)
        except Exception as ex:
            import traceback
            traceback.print_exc()
            return {"success": False, "message": f"Voice join timed out/failed: {str(ex)}"}

    def leave_channel(self) -> Dict[str, Any]:
        self._save_state(None)
        if not HAS_DISCORD_PY or not self.loop:
            return {"success": True, "message": "Disconnected."}

        async def _async_leave():
            if self.voice_client and self.voice_client.is_connected():
                await self.voice_client.disconnect(force=True)
                self.voice_client = None
                return {"success": True, "message": "Bot left voice channel."}
            return {"success": True, "message": "Bot was not in a voice channel."}

        try:
            future = asyncio.run_coroutine_threadsafe(_async_leave(), self.loop)
            return future.result(timeout=5)
        except Exception as ex:
            return {"success": True, "message": f"Left voice channel: {str(ex)}"}

    def start_recording(self, sink_callback) -> Dict[str, Any]:
        if not HAS_DISCORD_PY:
            return {"success": False, "message": "No HAS_DISCORD_PY"}
        if not self.loop:
            return {"success": False, "message": "No self.loop"}
        if not self.voice_client and self.bot.voice_clients:
            self.voice_client = self.bot.voice_clients[0]
        if not self.voice_client:
            return {"success": False, "message": "No self.voice_client"}
        
        async def _async_start():
            if not self.voice_client.is_connected():
                return {"success": False, "message": "Voice client disconnected."}
            try:
                sink = discord.sinks.WaveSink()
                if not hasattr(sink, '__sink_listeners__'):
                    sink.__sink_listeners__ = []
                if not hasattr(sink, 'walk_children'):
                    sink.walk_children = lambda: iter([sink])
                self.voice_client.start_recording(
                    sink,
                    sink_callback
                )
                return {"success": True, "message": "Recording started via Pycord Sink."}
            except Exception as e:
                return {"success": False, "message": f"Failed to start pycord recording: {e}"}
                
        try:
            future = asyncio.run_coroutine_threadsafe(_async_start(), self.loop)
            return future.result(timeout=10)
        except Exception as e:
            return {"success": False, "message": f"Recording timeout: {e}"}

    def stop_recording(self) -> Dict[str, Any]:
        if not HAS_DISCORD_PY:
            return {"success": False, "message": "No HAS_DISCORD_PY"}
        if not self.loop:
            return {"success": False, "message": "No self.loop"}
        if not self.voice_client and self.bot.voice_clients:
            self.voice_client = self.bot.voice_clients[0]
        if not self.voice_client:
            return {"success": False, "message": "No self.voice_client"}
            
        async def _async_stop():
            if self.voice_client.is_connected():
                try:
                    self.voice_client.stop_recording()
                    return {"success": True, "message": "Recording stopped via Pycord Sink."}
                except Exception as e:
                    return {"success": False, "message": f"Failed to stop pycord recording: {e}"}
            return {"success": False, "message": "Voice client not connected."}
            
        try:
            future = asyncio.run_coroutine_threadsafe(_async_stop(), self.loop)
            return future.result(timeout=10)
        except Exception as e:
            return {"success": False, "message": f"Stop Recording timeout: {e}"}



class DiscordBotManager:
    """Manages Discord Voice Bot connection, per-user audio recording,
    deferred processing, and dispatch to low-resource background Whisper worker.
    """
    def __init__(self):
        self.channel_id: Optional[str] = None
        self.campaign_id: Optional[str] = None
        self.is_connected: bool = False
        self.is_recording: bool = False
        self.recording_start_time: Optional[float] = None
        self.has_pending_recording: bool = False
        self.pending_session_number: Optional[str] = None
        self.pending_recording_folder: Optional[str] = None
        self.pending_session_log_id: Optional[str] = None
        self.bot_token: Optional[str] = None
        self.live_bot = DiscordLiveBot()

    def update_token(self, token: str):
        self.bot_token = token
        os.environ["DISCORD_BOT_TOKEN"] = token
        if HAS_DISCORD_PY and token:
            self.live_bot.start(token)

    def join_voice_channel(self, campaign_id: str, channel_id: str, bot_token: str = None) -> Dict[str, Any]:
        """Connects the bot to the specified Discord Voice Channel."""
        clean_channel_id = str(channel_id).strip()
        if not clean_channel_id.isdigit():
            return {
                "success": False,
                "message": f"Invalid Voice Channel ID '{clean_channel_id[:20]}...'. Channel ID must be an 18-19 digit number (e.g. 948238042701905921). Ensure you right-clicked your Discord Voice Channel, not a bot token!"
            }

        self.campaign_id = campaign_id
        self.channel_id = clean_channel_id
        if bot_token: self.bot_token = bot_token

        # Start live bot only when optional Discord voice dependencies are installed
        if not (HAS_DISCORD_PY and HAS_PYDUB):
            return {
                "success": False,
                "message": "Live Discord voice recording requires optional packages (py-cord, pydub, pyogg) which are not bundled in core. Use CraigBot .zip upload in Story / Recaps for zero-setup multi-track audio."
            }

        if self.bot_token:
            self.live_bot.start(self.bot_token)
            res = self.live_bot.join_channel(clean_channel_id)
            if res.get("success"):
                self.is_connected = True
                print(f"[DiscordBotManager] Connected to Voice Channel '{clean_channel_id}' for Campaign '{campaign_id}'.")
                return {
                    "success": True,
                    "message": res.get("message"),
                    "channel_id": clean_channel_id,
                    "connected_users": res.get("connected_users", [])
                }
            else:
                self.is_connected = False
                print(f"[DiscordBotManager] Live bot join failed: {res.get('message')}")
                return {
                    "success": False,
                    "message": res.get("message", "Failed to join voice channel.")
                }

        return {
            "success": False,
            "message": "Discord Bot Token is not configured for live voice recording."
        }

    def leave_voice_channel(self) -> Dict[str, Any]:
        """Disconnects the bot from the active voice channel."""
        if self.is_recording:
            self.is_recording = False
        chan = self.channel_id
        self.is_connected = False
        self.channel_id = None

        if HAS_DISCORD_PY:
            self.live_bot.leave_channel()

        print(f"[DiscordBotManager] Left Voice Channel '{chan}'.")
        return {
            "success": True,
            "message": f"Discord Bot disconnected from voice channel '{chan}'."
        }

    async def _sink_callback(self, sink, *args):
        if not HAS_PYDUB or AudioSegment is None:
            print("[DiscordBotManager] pydub unavailable; skipping audio mix.")
            return
        try:
            print(f"[DiscordBotManager] Sink callback fired. Processing {len(sink.audio_data)} audio tracks.")
            combined = AudioSegment.empty()
            max_duration = 0
            
            # Load all audio segments
            segments = []
            for user_id, audio in sink.audio_data.items():
                audio.file.seek(0)
                seg = AudioSegment.from_file(audio.file, format="wav")
                segments.append(seg)
                if len(seg) > max_duration:
                    max_duration = len(seg)
                    
            if not segments:
                print("[DiscordBotManager] No audio data captured.")
                return

            # Pad shorter segments with silence to match max_duration
            padded_segments = []
            for seg in segments:
                padded = seg + AudioSegment.silent(duration=max_duration - len(seg))
                padded_segments.append(padded)
                
            # Mix all segments together
            mixed = padded_segments[0]
            for seg in padded_segments[1:]:
                mixed = mixed.overlay(seg)
                
            # Save the final mixed file
            filename = f"discord_sess{self.pending_session_number}_{int(time.time())}.wav"
            filepath = os.path.join(self.pending_recording_folder, filename)
            mixed.export(filepath, format="wav")
            print(f"[DiscordBotManager] Successfully mixed and saved audio to {filepath}")
            self.final_audio_path = filepath
        except Exception as e:
            import traceback
            traceback.print_exc()
            print(f"[DiscordBotManager] Sink callback failed: {e}")

    def start_recording(self, campaign_id: str, session_number: str = "1") -> Dict[str, Any]:
        """Begins per-user raw audio recording stream in the joined voice channel."""
        if not self.is_connected:
            return {"success": False, "message": "Bot is not connected to a voice channel."}
            
        self.pending_session_number = str(session_number)
        timestamp = int(time.time())
        folder_name = f"sess_{session_number}_{timestamp}"
        folder_path = os.path.join(recordings_dir, folder_name)
        os.makedirs(folder_path, exist_ok=True)
        self.pending_recording_folder = folder_path
        self.final_audio_path = None
        
        # Start Pycord recording
        res = self.live_bot.start_recording(self._sink_callback)
        if not res["success"]:
            return res
            
        self.is_recording = True
        self.recording_start_time = time.time()

        print(f"[DiscordBotManager] Pycord audio recording STARTED.")
        return {"success": True, "message": "Live audio recording started via Pycord."}

    def stop_recording(self, campaign_id: str, session_number: str, db_session) -> Dict[str, Any]:
        if not self.is_recording and not self.has_pending_recording:
            return {"success": False, "message": "No active recording in progress."}

        self.is_recording = False
        duration = int(time.time() - (self.recording_start_time or time.time()))
        
        # Stop Pycord recording
        res = self.live_bot.stop_recording()
        if not res["success"]:
            print(f"[DiscordBotManager] Warning: {res['message']}")
            
        # Wait up to 10 seconds for sink callback to finish saving final_audio_path
        for _ in range(20):
            if self.final_audio_path and os.path.exists(self.final_audio_path):
                break
            time.sleep(0.5)
            
        filepath = self.final_audio_path if self.final_audio_path else ""
        if not filepath:
            print("[DiscordBotManager] Error: No audio file was produced by sink.")
            
        print(f"[DiscordBotManager] Recording saved to '{filepath}' (Duration: {duration}s).")
        
        from db.models import Campaign, SessionLog

        campaign = db_session.query(Campaign).filter_by(id=campaign_id).first()

        log = db_session.query(SessionLog).filter_by(campaign_id=campaign_id, session_number=str(session_number)).first()
        if not log:
            log = SessionLog(
                id=str(uuid.uuid4()),
                campaign_id=campaign_id,
                session_number=str(session_number),
                generated_recap=f"Session {session_number} Discord audio recorded ({duration}s). Click 'Process Last Recording Data' to transcribe.",
                detected_intent={},
                is_draft=True,
                audio_file_path=filepath,
                transcription_status="pending",
                transcription_progress=0
            )
            db_session.add(log)
        else:
            log.audio_file_path = filepath
            log.transcription_status = "pending"
            log.transcription_progress = 0
            log.generated_recap = f"Session {session_number} Discord audio recorded ({duration}s). Click 'Process Last Recording Data' to transcribe."

        db_session.commit()
        db_session.refresh(log)

        self.has_pending_recording = True
        self.pending_session_number = str(session_number)
        self.pending_session_log_id = log.id

        return {
            "success": True,
            "session_log_id": log.id,
            "session_number": session_number,
            "has_pending_recording": True,
            "audio_file": filepath,
            "message": f"Recording stopped. Session {session_number} audio data saved and ready for processing."
        }

    def process_pending_recording(self, campaign_id: str, db_session) -> Dict[str, Any]:
        """Triggers Opus decoding and low-resource background Whisper transcription on the last recorded audio data."""
        if not self.has_pending_recording or not self.pending_session_log_id:
            from db.models import SessionLog
            log = db_session.query(SessionLog).filter_by(campaign_id=campaign_id, transcription_status="pending").first()
            if not log:
                return {"success": False, "message": "No pending recording data found to process."}
            self.pending_session_log_id = log.id
            self.pending_session_number = log.session_number
            filepath = log.audio_file_path or ""
        else:
            from db.models import SessionLog
            log = db_session.query(SessionLog).filter_by(id=self.pending_session_log_id).first()
            filepath = log.audio_file_path if log else ""

        if not log:
            return {"success": False, "message": "Pending session log not found."}

        log.transcription_status = "transcribing"
        log.transcription_progress = 5
        log.generated_recap = f"Session {log.session_number} Discord per-user Opus decoding and Whisper transcription in progress..."
        db_session.commit()

        from db.models import Campaign, AgentDirective
        from services.whisper_service import run_async_whisper_transcription
        from services.prompt_compiler import compile_agent_system_prompt

        campaign = db_session.query(Campaign).filter_by(id=campaign_id).first()
        mappings = campaign.discord_speaker_mappings if campaign else {}

        if campaign:
            try:
                compile_agent_system_prompt(str(campaign.id), "loremaster", db_session)
            except Exception as comp_err:
                print(f"[DiscordBotManager] Directive compilation note: {comp_err}")

        saved_tone_entry = db_session.query(AgentDirective).filter_by(
            campaign_id=campaign_id,
            agent_name="recap_tone_directive"
        ).first()
        recap_dir = (
            (saved_tone_entry.system_prompt.strip() if (saved_tone_entry and saved_tone_entry.system_prompt and saved_tone_entry.system_prompt.strip()) else None)
            or "Theatrical narrative continuity focusing on dramatic weight with zero mechanics, and 10 strong titles capturing pivotal events."
        )
        run_async_whisper_transcription(log.id, filepath, mappings, recap_directive=recap_dir)

        self.has_pending_recording = False
        session_num = self.pending_session_number
        self.pending_session_number = None

        return {
            "success": True,
            "session_log_id": log.id,
            "session_number": session_num,
            "message": f"Started processing and transcribing per-user audio for Session {session_num}."
        }

    def get_status(self) -> Dict[str, Any]:
        """Returns current bot connection, recording, and pending processing status."""
        connected_users = []
        if HAS_DISCORD_PY and self.live_bot.voice_client and self.live_bot.voice_client.is_connected():
            self.is_connected = True
            channel = self.live_bot.voice_client.channel
            self.channel_id = str(channel.id)
            for m in channel.members:
                if not m.bot:
                    if m.display_name and m.display_name.lower() != m.name.lower():
                        connected_users.append(f"{m.name} ({m.display_name})")
                    else:
                        connected_users.append(m.name)

        return {
            "is_connected": self.is_connected,
            "channel_id": self.channel_id,
            "is_recording": self.is_recording,
            "has_pending_recording": self.has_pending_recording,
            "pending_session_number": self.pending_session_number,
            "token_configured": bool(self.bot_token),
            "connected_users": connected_users,
            "live_voice_supported": bool(HAS_DISCORD_PY and HAS_PYDUB),
        }

discord_bot_manager = DiscordBotManager()

