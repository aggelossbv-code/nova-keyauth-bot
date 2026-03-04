import discord
from discord.ext import commands
from discord import app_commands
from discord.ui import Button, View, Modal, TextInput
from http.server import HTTPServer, BaseHTTPRequestHandler
import asyncio
import json
import hashlib
import secrets
from datetime import datetime, timedelta
import sqlite3
from typing import Optional
import os
import threading

# Bot configuration
DISCORD_TOKEN = os.environ.get('DISCORD_TOKEN', "MTQ3ODc1MTY0OTM3MDQ3MjU4OQ.Gnx_wh.M7drpg0hxQ-s9y1kayponbI2ovdk3OtVGkeFgA")
GUILD_ID = int(os.environ.get('GUILD_ID', 1058795236677144617))
ADMIN_ROLE_ID = int(os.environ.get('ADMIN_ROLE_ID', 1478766224971272192))
API_PORT = int(os.environ.get('PORT', 8080))
API_SECRET = os.environ.get('API_SECRET', "0857e621ca2d03c96efeec4c5c31c08236cd41c7992188e2abb223e05159c2a6")

# Database setup
def init_db():
    conn = sqlite3.connect('licenses.db')
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS licenses
                 (license_key TEXT PRIMARY KEY,
                  discord_id INTEGER,
                  username TEXT,
                  hwid TEXT,
                  created_at TEXT,
                  expires_at TEXT,
                  last_login TEXT,
                  is_active INTEGER DEFAULT 1)''')
    conn.commit()
    conn.close()

init_db()

intents = discord.Intents.default()
intents.message_content = True
intents.members = True
bot = commands.Bot(command_prefix='!', intents=intents)

def generate_license_key():
    return f"NOVA-{secrets.token_hex(8).upper()}"

def hash_hwid(hwid: str) -> str:
    return hashlib.sha256(hwid.encode()).hexdigest()

def create_license(discord_id: int, username: str, days: int = 30) -> str:
    conn = sqlite3.connect('licenses.db')
    c = conn.cursor()
    license_key = generate_license_key()
    created_at = datetime.now().isoformat()
    expires_at = (datetime.now() + timedelta(days=days)).isoformat()
    c.execute('''INSERT INTO licenses (license_key, discord_id, username, created_at, expires_at)
                 VALUES (?, ?, ?, ?, ?)''',
              (license_key, discord_id, username, created_at, expires_at))
    conn.commit()
    conn.close()
    return license_key

def verify_license_db(username: str, password: str, license_key: str, hwid: str) -> dict:
    """Verify license from database"""
    try:
        conn = sqlite3.connect('licenses.db')
        c = conn.cursor()
        c.execute('SELECT * FROM licenses WHERE license_key = ?', (license_key,))
        result = c.fetchone()
        
        if not result:
            conn.close()
            return {"success": False, "message": "Invalid license key"}
        
        license_data = {
            "license_key": result[0],
            "discord_id": result[1],
            "username": result[2],
            "hwid": result[3],
            "created_at": result[4],
            "expires_at": result[5],
            "last_login": result[6],
            "is_active": result[7]
        }
        
        if not license_data["is_active"]:
            conn.close()
            return {"success": False, "message": "License disabled"}
        
        expires_at = datetime.fromisoformat(license_data["expires_at"])
        if datetime.now() > expires_at:
            conn.close()
            return {"success": False, "message": "License expired"}
        
        hashed_hwid = hash_hwid(hwid)
        if license_data["hwid"] is None:
            c.execute('UPDATE licenses SET hwid = ?, last_login = ? WHERE license_key = ?',
                      (hashed_hwid, datetime.now().isoformat(), license_key))
            conn.commit()
            conn.close()
            return {"success": True, "message": "License verified and HWID bound"}
        elif license_data["hwid"] != hashed_hwid:
            conn.close()
            return {"success": False, "message": "HWID mismatch - license bound to another PC"}
        
        c.execute('UPDATE licenses SET last_login = ? WHERE license_key = ?',
                  (datetime.now().isoformat(), license_key))
        conn.commit()
        conn.close()
        return {"success": True, "message": "License verified"}
    except Exception as e:
        return {"success": False, "message": f"Database error: {str(e)}"}

def delete_license(license_key: str) -> bool:
    conn = sqlite3.connect('licenses.db')
    c = conn.cursor()
    c.execute('DELETE FROM licenses WHERE license_key = ?', (license_key,))
    deleted = c.rowcount > 0
    conn.commit()
    conn.close()
    return deleted

def reset_hwid(license_key: str) -> bool:
    conn = sqlite3.connect('licenses.db')
    c = conn.cursor()
    c.execute('UPDATE licenses SET hwid = NULL WHERE license_key = ?', (license_key,))
    updated = c.rowcount > 0
    conn.commit()
    conn.close()
    return updated

def get_license_info(license_key: str) -> Optional[dict]:
    conn = sqlite3.connect('licenses.db')
    c = conn.cursor()
    c.execute('SELECT * FROM licenses WHERE license_key = ?', (license_key,))
    result = c.fetchone()
    conn.close()
    if not result:
        return None
    return {
        "license_key": result[0],
        "discord_id": result[1],
        "username": result[2],
        "hwid": result[3],
        "created_at": result[4],
        "expires_at": result[5],
        "last_login": result[6],
        "is_active": result[7]
    }

def get_all_licenses() -> list:
    conn = sqlite3.connect('licenses.db')
    c = conn.cursor()
    c.execute('SELECT * FROM licenses ORDER BY created_at DESC')
    results = c.fetchall()
    conn.close()
    licenses = []
    for result in results:
        licenses.append({
            "license_key": result[0],
            "discord_id": result[1],
            "username": result[2],
            "hwid": result[3],
            "created_at": result[4],
            "expires_at": result[5],
            "last_login": result[6],
            "is_active": result[7]
        })
    return licenses

# HTTP API Handler
class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path == '/verify':
            try:
                content_length = int(self.headers['Content-Length'])
                post_data = self.rfile.read(content_length)
                data = json.loads(post_data.decode('utf-8'))
                
                print(f"[API] Received request from: {data.get('username')}")
                
                # Check API secret
                if data.get('api_secret') != API_SECRET:
                    response = {"success": False, "message": "Invalid API secret"}
                    print("[API] ERROR: Invalid API secret")
                else:
                    # Verify license
                    response = verify_license_db(
                        data.get('username', ''),
                        data.get('password', ''),
                        data.get('license', ''),
                        data.get('hwid', '')
                    )
                    print(f"[API] Response: {response['message']}")
                
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps(response).encode())
            except Exception as e:
                print(f"[API] ERROR: {e}")
                response = {"success": False, "message": str(e)}
                self.send_response(500)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps(response).encode())
        else:
            self.send_response(404)
            self.end_headers()
    
    def log_message(self, format, *args):
        pass

# Start HTTP API in background thread
def start_http_api():
    print(f"[API] Starting HTTP server on port {API_PORT}...")
    server = HTTPServer(('127.0.0.1', API_PORT), Handler)
    print(f"[API] Server ready on http://127.0.0.1:{API_PORT}")
    server.serve_forever()

# Discord Bot Modals and Views
class GenerateLicenseModal(Modal, title="Generate License"):
    user_id = TextInput(label="User ID", placeholder="Enter Discord User ID", required=True)
    days = TextInput(label="Days Valid", placeholder="Enter number of days (default: 30)", required=False, default="30")
    
    async def on_submit(self, interaction: discord.Interaction):
        try:
            user_id = int(self.user_id.value)
            days = int(self.days.value) if self.days.value else 30
            user = await interaction.guild.fetch_member(user_id)
            if not user:
                await interaction.response.send_message("❌ User not found!", ephemeral=True)
                return
            license_key = create_license(user.id, str(user), days)
            embed = discord.Embed(title="✅ License Generated", description=f"License created for {user.mention}", color=discord.Color.green())
            embed.add_field(name="License Key", value=f"```{license_key}```", inline=False)
            embed.add_field(name="Valid For", value=f"{days} days", inline=True)
            embed.add_field(name="Expires", value=f"<t:{int((datetime.now() + timedelta(days=days)).timestamp())}:R>", inline=True)
            await interaction.response.send_message(embed=embed, ephemeral=True)
            try:
                dm_embed = discord.Embed(title="🔑 Your Nova License", description="Your license key has been generated!", color=discord.Color.purple())
                dm_embed.add_field(name="License Key", value=f"```{license_key}```", inline=False)
                dm_embed.add_field(name="Valid For", value=f"{days} days", inline=False)
                dm_embed.set_footer(text="Keep this key safe and don't share it with anyone!")
                await user.send(embed=dm_embed)
            except:
                pass
        except ValueError:
            await interaction.response.send_message("❌ Invalid input! Please enter valid numbers.", ephemeral=True)
        except Exception as e:
            await interaction.response.send_message(f"❌ Error: {str(e)}", ephemeral=True)

class DeleteLicenseModal(Modal, title="Delete License"):
    license_key = TextInput(label="License Key", placeholder="Enter license key to delete", required=True)
    async def on_submit(self, interaction: discord.Interaction):
        if delete_license(self.license_key.value):
            await interaction.response.send_message(f"✅ License `{self.license_key.value}` has been deleted!", ephemeral=True)
        else:
            await interaction.response.send_message(f"❌ License `{self.license_key.value}` not found!", ephemeral=True)

class ResetHWIDModal(Modal, title="Reset HWID"):
    license_key = TextInput(label="License Key", placeholder="Enter license key to reset HWID", required=True)
    async def on_submit(self, interaction: discord.Interaction):
        if reset_hwid(self.license_key.value):
            await interaction.response.send_message(f"✅ HWID reset for license `{self.license_key.value}`!", ephemeral=True)
        else:
            await interaction.response.send_message(f"❌ License `{self.license_key.value}` not found!", ephemeral=True)

class CheckLicenseModal(Modal, title="Check License"):
    license_key = TextInput(label="License Key", placeholder="Enter license key to check", required=True)
    async def on_submit(self, interaction: discord.Interaction):
        license_data = get_license_info(self.license_key.value)
        if not license_data:
            await interaction.response.send_message("❌ License not found!", ephemeral=True)
            return
        expires_at = datetime.fromisoformat(license_data["expires_at"])
        is_expired = datetime.now() > expires_at
        embed = discord.Embed(title="🔍 License Information", color=discord.Color.red() if is_expired else discord.Color.green())
        embed.add_field(name="License Key", value=f"```{license_data['license_key']}```", inline=False)
        embed.add_field(name="User", value=license_data['username'], inline=True)
        embed.add_field(name="Status", value="🔴 Expired" if is_expired else "🟢 Active", inline=True)
        embed.add_field(name="HWID Bound", value="✅ Yes" if license_data['hwid'] else "❌ No", inline=True)
        embed.add_field(name="Created", value=f"<t:{int(datetime.fromisoformat(license_data['created_at']).timestamp())}:R>", inline=True)
        embed.add_field(name="Expires", value=f"<t:{int(expires_at.timestamp())}:R>", inline=True)
        if license_data['last_login']:
            embed.add_field(name="Last Login", value=f"<t:{int(datetime.fromisoformat(license_data['last_login']).timestamp())}:R>", inline=True)
        await interaction.response.send_message(embed=embed, ephemeral=True)

class LicenseMenuView(View):
    def __init__(self):
        super().__init__(timeout=None)
    
    @discord.ui.button(label="Generate License", style=discord.ButtonStyle.green, emoji="➕", row=0)
    async def generate_button(self, interaction: discord.Interaction, button: Button):
        if ADMIN_ROLE_ID not in [role.id for role in interaction.user.roles]:
            await interaction.response.send_message("❌ You don't have permission to use this!", ephemeral=True)
            return
        await interaction.response.send_modal(GenerateLicenseModal())
    
    @discord.ui.button(label="Delete License", style=discord.ButtonStyle.red, emoji="🗑️", row=0)
    async def delete_button(self, interaction: discord.Interaction, button: Button):
        if ADMIN_ROLE_ID not in [role.id for role in interaction.user.roles]:
            await interaction.response.send_message("❌ You don't have permission to use this!", ephemeral=True)
            return
        await interaction.response.send_modal(DeleteLicenseModal())
    
    @discord.ui.button(label="Reset HWID", style=discord.ButtonStyle.blurple, emoji="🔄", row=0)
    async def reset_button(self, interaction: discord.Interaction, button: Button):
        if ADMIN_ROLE_ID not in [role.id for role in interaction.user.roles]:
            await interaction.response.send_message("❌ You don't have permission to use this!", ephemeral=True)
            return
        await interaction.response.send_modal(ResetHWIDModal())
    
    @discord.ui.button(label="Check License", style=discord.ButtonStyle.gray, emoji="🔍", row=1)
    async def check_button(self, interaction: discord.Interaction, button: Button):
        await interaction.response.send_modal(CheckLicenseModal())
    
    @discord.ui.button(label="List All Licenses", style=discord.ButtonStyle.gray, emoji="📋", row=1)
    async def list_button(self, interaction: discord.Interaction, button: Button):
        if ADMIN_ROLE_ID not in [role.id for role in interaction.user.roles]:
            await interaction.response.send_message("❌ You don't have permission to use this!", ephemeral=True)
            return
        licenses = get_all_licenses()
        if not licenses:
            await interaction.response.send_message("📋 No licenses found!", ephemeral=True)
            return
        pages = []
        for i in range(0, len(licenses), 10):
            embed = discord.Embed(title=f"📋 All Licenses (Page {i//10 + 1}/{(len(licenses)-1)//10 + 1})", color=discord.Color.blue())
            for license_data in licenses[i:i+10]:
                expires_at = datetime.fromisoformat(license_data["expires_at"])
                is_expired = datetime.now() > expires_at
                status = "🔴 Expired" if is_expired else "🟢 Active"
                hwid_status = "✅" if license_data['hwid'] else "❌"
                embed.add_field(name=f"{license_data['license_key']}", value=f"User: {license_data['username']}\nStatus: {status} | HWID: {hwid_status}\nExpires: <t:{int(expires_at.timestamp())}:R>", inline=False)
            pages.append(embed)
        await interaction.response.send_message(embed=pages[0], ephemeral=True)

@bot.event
async def on_ready():
    print(f'[BOT] {bot.user} has connected to Discord!')
    print(f'[BOT] API Secret: {API_SECRET}')
    try:
        synced = await bot.tree.sync()
        print(f"[BOT] Synced {len(synced)} command(s) globally")
        guild = discord.Object(id=GUILD_ID)
        bot.tree.copy_global_to(guild=guild)
        await bot.tree.sync(guild=guild)
        print(f"[BOT] Synced commands to guild {GUILD_ID}")
    except Exception as e:
        print(f"[BOT] Failed to sync commands: {e}")

@bot.tree.command(name="menu", description="Open the license management menu")
async def menu(interaction: discord.Interaction):
    try:
        print(f"[BOT] Menu command called by {interaction.user}")
        embed = discord.Embed(title="🔑 Nova License Management", description="Select an option below to manage licenses:", color=discord.Color.purple())
        embed.add_field(name="➕ Generate License", value="Create a new license key for a user", inline=False)
        embed.add_field(name="🗑️ Delete License", value="Permanently delete a license key", inline=False)
        embed.add_field(name="🔄 Reset HWID", value="Reset HWID binding for a license", inline=False)
        embed.add_field(name="🔍 Check License", value="View detailed license information", inline=False)
        embed.add_field(name="📋 List All Licenses", value="View all licenses in the database", inline=False)
        embed.set_footer(text="Nova KeyAuth System")
        view = LicenseMenuView()
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)
        print("[BOT] Menu sent successfully")
    except Exception as e:
        print(f"[BOT] Error in menu command: {e}")
        import traceback
        traceback.print_exc()

# HTTP API Handler
class APIHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path == '/verify':
            try:
                content_length = int(self.headers['Content-Length'])
                post_data = self.rfile.read(content_length)
                data = json.loads(post_data.decode('utf-8'))
                
                print(f"[API] License check: {data.get('license')}")
                
                if data.get('api_secret') != API_SECRET:
                    response = {"success": False, "message": "Invalid API secret"}
                    print("[API] Invalid API secret")
                else:
                    response = verify_license_db(
                        data.get('username', ''),
                        data.get('password', ''),
                        data.get('license', ''),
                        data.get('hwid', '')
                    )
                    print(f"[API] {response['message']}")
                
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps(response).encode())
            except Exception as e:
                print(f"[API] ERROR: {e}")
                response = {"success": False, "message": str(e)}
                self.send_response(500)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps(response).encode())
        else:
            self.send_response(404)
            self.end_headers()
    
    def log_message(self, format, *args):
        pass

def run_http_server():
    server = HTTPServer(('127.0.0.1', API_PORT), APIHandler)
    print(f"[API] HTTP server listening on http://127.0.0.1:{API_PORT}")
    server.serve_forever()

if __name__ == "__main__":
    print("=" * 60)
    print("  Nova Discord KeyAuth Bot + API Server")
    print("=" * 60)
    
    # Start HTTP API in background thread
    api_thread = threading.Thread(target=run_http_server, daemon=True)
    api_thread.start()
    
    # Start Discord bot
    bot.run(DISCORD_TOKEN)
