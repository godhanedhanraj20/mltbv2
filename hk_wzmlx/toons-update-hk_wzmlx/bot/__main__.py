import os
import requests
from time import time, monotonic
from datetime import datetime
from sys import executable
from os import execl as osexecl
from asyncio import create_subprocess_exec, create_task, gather, run as asyrun, sleep as asleep
from uuid import uuid4
from base64 import b64decode
from importlib import import_module, reload
from urllib.parse import urlparse

from requests import get as rget
from typing import Union
from pytz import timezone
from bs4 import BeautifulSoup
from signal import signal, SIGINT
from aiofiles.os import path as aiopath, remove as aioremove
from aiofiles import open as aiopen
from pyrogram import idle, enums
from pyrogram.enums import ChatMemberStatus, ChatType, MessageEntityType
from pyrogram.handlers import MessageHandler, CallbackQueryHandler
from pyrogram.filters import command, private, regex
from pyrogram.types import Message, InlineKeyboardMarkup, InlineKeyboardButton
from pyrogram.errors import UserNotParticipant

from bot import bot, user, bot_name, config_dict, user_data, botStartTime, LOGGER, Interval, DATABASE_URL, QbInterval, INCOMPLETE_TASK_NOTIFIER, scheduler, bot_cache
from bot.scrape import convert_time, direct_link_checker, is_excep_link
from bot.version import get_version
from .helper.ext_utils.bot_utils import get_readable_time, cmd_exec, sync_to_async, new_task, set_commands, update_user_ldata, get_stats
from .helper.ext_utils.fs_utils import start_cleanup, clean_all, exit_clean_up
from .helper.ext_utils.db_handler import DbManger
from .helper.telegram_helper.bot_commands import BotCommands
from .helper.telegram_helper.message_utils import sendMessage, editMessage, editReplyMarkup, sendFile, deleteMessage, delete_all_messages
from .helper.telegram_helper.filters import CustomFilters
from .helper.telegram_helper.button_build import ButtonMaker
from .helper.listeners.aria2_listener import start_aria2_listener
from .helper.themes import BotTheme
from .modules import authorize, clone, gd_count, gd_delete, gd_list, cancel_mirror, mirror_leech, status, torrent_search, torrent_select, ytdlp, \
                     rss, shell, eval, users_settings, bot_settings, speedtest, save_msg, images, imdb, anilist, mediainfo, mydramalist, gen_pyro_sess, \
                     gd_clean, broadcast, category_select, bypass

async def stats(client, message):
    msg, btns = await get_stats(message)
    await sendMessage(message, msg, btns, photo='IMAGES')

@new_task
async def start(client, message):
    buttons = ButtonMaker()
    buttons.ubutton(BotTheme('ST_BN1_NAME'), BotTheme('ST_BN1_URL'))
    buttons.ubutton(BotTheme('ST_BN2_NAME'), BotTheme('ST_BN2_URL'))
    reply_markup = buttons.build_menu(2)
    if len(message.command) > 1 and message.command[1] == "wzmlx":
        await deleteMessage(message)
    elif len(message.command) > 1 and config_dict['TOKEN_TIMEOUT']:
        userid = message.from_user.id
        encrypted_url = message.command[1]
        input_token, pre_uid = (b64decode(encrypted_url.encode()).decode()).split('&&')
        if int(pre_uid) != userid:
            return await sendMessage(message, BotTheme('OWN_TOKEN_GENERATE'))
        data = user_data.get(userid, {})
        if 'token' not in data or data['token'] != input_token:
            return await sendMessage(message, BotTheme('USED_TOKEN'))
        elif config_dict['LOGIN_PASS'] is not None and data['token'] == config_dict['LOGIN_PASS']:
            return await sendMessage(message, BotTheme('LOGGED_PASSWORD'))
        buttons.ibutton(BotTheme('ACTIVATE_BUTTON'), f'pass {input_token}', 'header')
        reply_markup = buttons.build_menu(2)
        msg = BotTheme('TOKEN_MSG', token=input_token, validity=get_readable_time(int(config_dict["TOKEN_TIMEOUT"])))
        return await sendMessage(message, msg, reply_markup)
    elif await CustomFilters.authorized(client, message):
        start_string = BotTheme('ST_MSG', help_command=f"/{BotCommands.HelpCommand}")
        await sendMessage(message, start_string, reply_markup, photo='IMAGES')
    elif config_dict['BOT_PM']:
        await sendMessage(message, BotTheme('ST_BOTPM'), reply_markup, photo='IMAGES')
    else:
        await sendMessage(message, BotTheme('ST_UNAUTH'), reply_markup, photo='IMAGES')
    await DbManger().update_pm_users(message.from_user.id)


async def token_callback(_, query):
    user_id = query.from_user.id
    input_token = query.data.split()[1]
    data = user_data.get(user_id, {})
    if 'token' not in data or data['token'] != input_token:
        return await query.answer('Already Used, Generate New One', show_alert=True)
    update_user_ldata(user_id, 'token', str(uuid4()))
    update_user_ldata(user_id, 'time', time())
    await query.answer('Activated Temporary Token!', show_alert=True)
    kb = query.message.reply_markup.inline_keyboard[1:]
    kb.insert(0, [InlineKeyboardButton(BotTheme('ACTIVATED'), callback_data='pass activated')])
    await editReplyMarkup(query.message, InlineKeyboardMarkup(kb))


async def login(_, message):
    if config_dict['LOGIN_PASS'] is None:
        return
    elif len(message.command) > 1:
        user_id = message.from_user.id
        input_pass = message.command[1]
        if user_data.get(user_id, {}).get('token', '') == config_dict['LOGIN_PASS']:
            return await sendMessage(message, BotTheme('LOGGED_IN'))
        if input_pass != config_dict['LOGIN_PASS']:
            return await sendMessage(message, BotTheme('INVALID_PASS'))
        update_user_ldata(user_id, 'token', config_dict['LOGIN_PASS'])
        return await sendMessage(message, BotTheme('PASS_LOGGED'))
    else:
        await sendMessage(message, BotTheme('LOGIN_USED'))



async def restart(client, message):
    restart_message = await sendMessage(message, BotTheme('RESTARTING'))
    if scheduler.running:
        scheduler.shutdown(wait=False)
    await delete_all_messages()
    for interval in [QbInterval, Interval]:
        if interval:
            interval[0].cancel()
    await sync_to_async(clean_all)
    proc1 = await create_subprocess_exec('pkill', '-9', '-f', f'gunicorn|{bot_cache["pkgs"][-1]}')
    proc2 = await create_subprocess_exec('python3', 'update.py')
    await gather(proc1.wait(), proc2.wait())
    async with aiopen(".restartmsg", "w") as f:
        await f.write(f"{restart_message.chat.id}\n{restart_message.id}\n")
    osexecl(executable, executable, "-m", "bot")


async def ping(_, message):
    start_time = monotonic()
    reply = await sendMessage(message, BotTheme('PING'))
    end_time = monotonic()
    await editMessage(reply, BotTheme('PING_VALUE', value=int((end_time - start_time) * 1000)))

#---------stickerid-----------#
async def stickerid(bot, message):
    processing_message = await message.reply("<b>Processing... Please wait</b>", quote=True)
    if message.reply_to_message and message.reply_to_message.sticker:
        sticker_id = message.reply_to_message.sticker.file_id
        share_button = InlineKeyboardMarkup(
            [[InlineKeyboardButton("Share Sticker ID", url=f"https://t.me/share/url?url={sticker_id}")]]
        )
        ist = timezone('Asia/Kolkata')
        current_day = datetime.now(ist).strftime('%A')
        current_date = datetime.now(ist).strftime('%d-%m-%Y')
        current_time = datetime.now(ist).strftime('%I:%M:%S %p')  # 12-hour format with AM/PM
        await processing_message.edit_text(
            f"<b>Sticker Upload Successfully!</b>\n\n"
            f"<b>┌ User Name :</b> {message.from_user.mention}\n"
            f"<b>├ User ID :</b> <code>{message.from_user.id}</code>\n"
            f"<b>├ Day :</b> {current_day}\n"
            f"<b>├ Date :</b> {current_date}\n"
            f"<b>└ Time :</b> {current_time}\n\n"
            f"<b>➻ Sticker ID :</b> <code>{sticker_id}</code>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=share_button
        )
    elif message.reply_to_message:
        await processing_message.edit_text("<b>Oops !! Not a sticker file</b>", parse_mode=enums.ParseMode.HTML)
    else:
        await processing_message.edit_text("<b>Reply to any sticker to get the sticker ID</b>", parse_mode=enums.ParseMode.HTML)
      
def extract_user(message: Message) -> Union[int, str]:
    user_id = None
    user_first_name = None
    if message.reply_to_message:
        user_id = message.reply_to_message.from_user.id
        user_first_name = message.reply_to_message.from_user.first_name

    elif len(message.command) > 1:
        if (len(message.entities) > 1 and message.entities[1].type == enums.MessageEntityType.TEXT_MENTION):
            required_entity = message.entities[1]
            user_id = required_entity.user.id
            user_first_name = required_entity.user.first_name
        else:
            user_id = message.command[1]
            user_first_name = user_id
        try:
            user_id = int(user_id)
        except ValueError:
            pass
    else:
        user_id = message.from_user.id
        user_first_name = message.from_user.first_name
    return (user_id, user_first_name)

#-------------info--------------#
async def info(client, message):
    status_message = await message.reply_text("<b>Fetching user info...</b>")
    await status_message.edit("<b>Processing user info...</b>")   
    from_user_id, _ = extract_user(message)  # Ensure this function is defined in your code.
    try:
        from_user = await client.get_users(from_user_id)
    except Exception as error:
        return await status_message.edit(f"<b>Error fetching user: {str(error)}</b>") 
    if not from_user:
        return await status_message.edit("<b>No valid user ID or message specified.</b>")
    try:
        user_profile = await client.get_chat(from_user.id)
        bio = user_profile.bio or "<b>Not Available</b>"  # Fetching the bio from user profile
    except Exception as error:
        bio = "<b>Not Available</b>"  # Default if unable to fetch bio
      
    # Fetching the number of profile photos
    try:
        photos = await client.get_profile_photos(from_user.id)
        profile_photos_count = len(photos.photos)  # Number of profile photos
    except Exception as error:
        profile_photos_count = "<b>Unable to retrieve</b>"  # Default if unable to fetch profile photos

    # Collecting user information
    first_name = from_user.first_name or "<b>None</b>"
    last_name = from_user.last_name or "<b>None</b>"
    telegram_id = from_user.id
    username = from_user.username or "<b>None</b>"
    dc_id = getattr(from_user, 'dc_id', "[User Doesn't Have A Valid DP]")
    phone_number = from_user.phone_number or "<b>Not Available</b>"
    is_premium = "Yes" if from_user.is_premium else "No"

    # Fetch last seen or online status
    if from_user.status == enums.UserStatus.ONLINE:
        last_seen = "Online"
    elif from_user.status == enums.UserStatus.OFFLINE:
        last_seen = from_user.last_online_date.strftime("%Y.%m.%d %H:%M:%S")
    else:
        last_seen = "<b>Private</b>"

    # Fetching user’s language code (if available)
    language_code = from_user.language_code or "<b>Not Available</b>"

    # Output message formatting
    message_out_str = (
        f"<b>┌ First Name:</b> {first_name}\n"
        f"<b>├ Last Name:</b> {last_name}\n"
        f"<b>├ Telegram ID:</b> <code>{telegram_id}</code>\n"
        f"<b>├ Data Centre:</b> <code>{dc_id}</code>\n"
        f"<b>├ Username:</b> @{username}\n"
        f"<b>├ Phone Number:</b> {phone_number}\n"
        f"<b>├ Premium User:</b> {is_premium}\n"
        f"<b>├ Last Seen:</b> {last_seen}\n"  # Displaying last seen
        f"<b>├ Language:</b> {language_code}\n"  # Displaying language
        f"<b>├ Profile Photos:</b> {profile_photos_count}\n"  # Displaying profile photo count
        f"<b>├ User 𝖫𝗂𝗇𝗄:</b> <a href='tg://user?id={telegram_id}'><b>Click Here</b></a>\n"
    )    
    # Check if the message is from a supergroup or channel and if the user is part of the chat
    if message.chat.type in (enums.ChatType.SUPERGROUP, enums.ChatType.CHANNEL):
        try:
            chat_member = await message.chat.get_member(telegram_id)
            joined_date = chat_member.joined_date.strftime("%Y.%m.%d %H:%M:%S") if chat_member.joined_date else datetime.now().strftime("%Y.%m.%d %H:%M:%S")
            message_out_str += f"<b>├ Joined this Chat on:</b> <code>{joined_date}</code>\n"
            
            # Checking if the user is an admin
            if chat_member.status in (enums.ChatMemberStatus.ADMINISTRATOR, enums.ChatMemberStatus.OWNER):
                message_out_str += "<b>├ Status:</b> <code>Admin</code>\n"
            else:
                message_out_str += "<b>├ Status:</b> <code>Member</code>\n"
                
        except UserNotParticipant:
            message_out_str += "<b>├ Status:</b> <code>Not a participant</code>\n"
    message_out_str += f"<b>└ Bio:</b> {bio}\n"
    # Inline buttons for the message
    #InlineKeyboardButton(text="Close", callback_data=f'wzmlx {user_id} close')
    user_id = message.from_user.id
    buttons = [[InlineKeyboardButton('Close Info', callback_data=f'wzmlx {user_id} close')]]
    reply_markup = InlineKeyboardMarkup(buttons)
    if from_user.photo:
        try:
            local_user_photo = await client.download_media(from_user.photo.big_file_id)
            await message.reply_photo(
                photo=local_user_photo,
                caption=message_out_str,
                quote=True,
                reply_markup=reply_markup,
                parse_mode=enums.ParseMode.HTML,
                disable_notification=True
            )
            os.remove(local_user_photo)
        except Exception as error:
            await status_message.edit(f"Error downloading photo: {str(error)}")
    else:
        await message.reply_photo(
            photo="https://envs.sh/wre.jpg",
            caption=message_out_str,
            quote=True,
            reply_markup=reply_markup,
            parse_mode=enums.ParseMode.HTML,
            disable_notification=True
        )
    await status_message.delete()
    
  
# async def telegraph(client, message: Message):
#     reply = message.reply_to_message
#     if not reply or not reply.media:
#         return await message.reply_text("Reply to a photo or video under 5 MB.")
#     if reply.document and reply.document.file_size > 5 * 1024 * 1024:
#         return await message.reply_text("File size limit is 5 MB.")
#     msg = await message.reply_text("Processing...")
#     try:
#         downloaded_media = await reply.download()

#         if not downloaded_media:
#             return await msg.edit_text("Something went wrong during download.")

#         with open(downloaded_media, "rb") as f:
#             data = f.read()

#             if len(data) > 5 * 1024 * 1024:
#                 os.remove(downloaded_media)
#                 return await msg.edit_text("File size exceeds 5 MB after download. Aborting upload.")

#             try:
#                 resp = requests.post("https://freeimage.host/api/1/upload", 
#                     files={"source": data},
#                     data={"key": "6d207e02198a847aa98d0a2a901485a5"} 
#                 )
#                 resp.raise_for_status()
#                 response_data = resp.json()
                
#                 if not response_data.get("success"):
#                     os.remove(downloaded_media)
#                     return await msg.edit_text(f"Upload failed: {response_data.get('error', {}).get('message', 'Unknown error')}")
                
#                 url = response_data.get("image", {}).get("url")
#             except requests.RequestException as e:
#                 os.remove(downloaded_media)
#                 return await msg.edit_text(f"Upload failed: {str(e)}")

#             parsed_url = urlparse(url)
#             ist = timezone('Asia/Kolkata')
#             current_day = datetime.now(ist).strftime('%A')
#             current_date = datetime.now(ist).strftime('%d-%m-%Y')
#             current_time = datetime.now(ist).strftime('%I:%M:%S %p') 

#             if parsed_url.scheme in ["http", "https"] and parsed_url.netloc:
#                 keyboard = InlineKeyboardMarkup(
#                     [
#                         [InlineKeyboardButton("View Link", url=url)],
#                         [InlineKeyboardButton("Share Link", url=f"https://telegram.me/share/url?url={url}")]
#                     ]
#                 )
#                 await msg.edit_text(
#                     f"<b>Telegraph Upload Successfully!</b>\n\n"
#                     f"<b>┌ User Name:</b> {message.from_user.mention}\n"
#                     f"<b>├ User ID:</b> <code>{message.from_user.id}</code>\n"
#                     f"<b>├ Day:</b> {current_day}\n"
#                     f"<b>├ Date:</b> {current_date}\n"
#                     f"<b>└ Time:</b> {current_time}",
#                     reply_markup=keyboard
#                 )
#             else:
#                 await msg.edit_text("The URL provided is not valid.")            
#             os.remove(downloaded_media)
#     except Exception as e:
#         await msg.edit_text(f"Error: {str(e)}")

async def telegraph(client, message: Message):
    reply = message.reply_to_message
    if not reply or not reply.media:
        return await message.reply_text("Reply to a photo or video under 5 MB.")
    if reply.document and reply.document.file_size > 5 * 1024 * 1024:
        return await message.reply_text("File size limit is 5 MB.")
    
    msg = await message.reply_text("Processing...")
    try:
        downloaded_media = await reply.download()

        if not downloaded_media:
            return await msg.edit_text("Something went wrong during download.")

        with open(downloaded_media, "rb") as f:
            data = f.read()

            if len(data) > 5 * 1024 * 1024:
                os.remove(downloaded_media)
                return await msg.edit_text("File size exceeds 5 MB after download. Aborting upload.")

            try:
                imgbb_api_key = "5adbbd557158c87b7bc5bf5a3920d495"
                form_data = {"key": imgbb_api_key}
                files = {"image": data}
                resp = requests.post("https://api.imgbb.com/1/upload", data=form_data, files=files)
                resp.raise_for_status()
                response_data = resp.json()
                
                if not response_data.get("success"):
                    raise Exception("Telegraph upload failed: " + str(response_data.get("error", {}).get("message", "Unknown error")))
                
                url = response_data["data"]["url"]
            except requests.RequestException as e:
                os.remove(downloaded_media)
                return await msg.edit_text(f"Upload failed: {str(e)}")

            ist = timezone('Asia/Kolkata')
            current_day = datetime.now(ist).strftime('%A')
            current_date = datetime.now(ist).strftime('%d-%m-%Y')
            current_time = datetime.now(ist).strftime('%I:%M:%S %p') 

            keyboard = InlineKeyboardMarkup(
                [
                    [InlineKeyboardButton("View Link", url=url)],
                    [InlineKeyboardButton("Share Link", url=f"https://telegram.me/share/url?url={url}")]
                ]
            )
            
            success_text = (
                f"<b>Telegraph Upload Successfully!</b>\n\n"
                f"<b>┌ User Name:</b> {message.from_user.mention}\n"
                f"<b>├ User ID:</b> <code>{message.from_user.id}</code>\n"
                f"<b>├ Day:</b> {current_day}\n"
                f"<b>├ Date:</b> {current_date}\n"
                f"<b>└ Time:</b> {current_time}"
            )
            
            try:
                await msg.edit_text(success_text, reply_markup=keyboard)
            except Exception:
                try:
                    await msg.delete()
                    await message.reply_text(success_text, reply_markup=keyboard)
                except Exception:
                    pass
            
            os.remove(downloaded_media)
    except Exception as e:
        await msg.edit_text(f"Error: {str(e)}")
      

async def scraping(client, message):
    uid = message.from_user.id
    reply_to = message.reply_to_message
    if reply_to and (reply_to.text or reply_to.caption):
        txt = reply_to.text or reply_to.caption
        entities = reply_to.entities or reply_to.caption_entities
    elif len(message.text.split()) > 1:
        txt = message.text
        entities = message.entities
    else:
        return await message.reply("<b>No Link Provided !</b>")

    wait_msg = await message.reply("<b>Scraping...</b>")
    start = time()

    link, tlinks, no = "", [], 0
    results = []
    for enty in entities:
        if enty.type == MessageEntityType.URL:
            link = txt[enty.offset : (enty.offset + enty.length)]
        elif enty.type == MessageEntityType.TEXT_LINK:
            link = enty.url

        if link:
            LOGGER.info(f"Scraping link: {link}")
            no += 1
            tlinks.append(link)
            try:
                result = await sync_to_async(direct_link_checker, link)
            except Exception as e:
                LOGGER.info(f"Failed to Scrape: {link} | Error: {e}")
                result = e
            results.append(result)
            link = ""

    parse_data = []
    for result, link in zip(results, tlinks):
        if isinstance(result, Exception):
            bp_link = f"\n<b>└ Scrape Error:</b> {result}"
        elif is_excep_link(link):
            bp_link = result
        elif isinstance(result, list):
            bp_link, ui = "", "└ "
            for ind, lplink in reversed(list(enumerate(result, start=1))):
                bp_link = f"\n{ui} <b>{ind}x Scraped Link:</b> {lplink}" + bp_link
                ui = "└ "
        else:
            # bp_link = f"\n<b>└ Scraped Link:</b> {result}"
            bp_link = f"\n<b>└ Scraped Link:</b>\n{result}"
          
        if is_excep_link(link):
            parse_data.append(f"{bp_link}\n\n")
        else:
            parse_data.append(f"┌ <b>Source Link:</b> {link}{bp_link}\n\n")

    end = time()

    ist = timezone('Asia/Kolkata')
    current_day = datetime.now(ist).strftime('%A')
    current_date = datetime.now(ist).strftime('%d-%m-%Y')
    current_time = datetime.now(ist).strftime('%I:%M:%S %p')

    if len(parse_data) != 0:
        parse_data[-1] = (
            parse_data[-1]
            + f"<b>┌ User Name : </b>{message.from_user.mention}\n"
              f"<b>├ User ID : </b> <code>{message.from_user.id}</code>\n"
              f"<b>├ Total Links :</b> <code>{no}</code>\n"
              f"<b>├ Results In :</b> <code>{convert_time(end - start)}</code>\n"
              f"<b>├ Day :</b> {current_day}\n"
              f"<b>├ Date :</b> {current_date}\n"
              f"<b>└ Time :</b> {current_time}\n"              
        )
    tg_txt = ""
    for tg_data in parse_data:
        tg_txt += tg_data
        if len(tg_txt) > 4000:
            await wait_msg.edit(tg_txt, disable_web_page_preview=True)
            wait_msg = await message.reply(
                "<i>Fetching...</i>", reply_to_message_id=wait_msg.id
            )
            tg_txt = ""
            await asleep(2.5)

    if tg_txt != "":
        await wait_msg.edit(tg_txt, disable_web_page_preview=True)
    else:
        await wait_msg.delete()

async def log(_, message):
    buttons = ButtonMaker()
    buttons.ibutton(BotTheme('LOG_DISPLAY_BT'), f'wzmlx {message.from_user.id} logdisplay')
    buttons.ibutton(BotTheme('WEB_PASTE_BT'), f'wzmlx {message.from_user.id} webpaste')
    await sendFile(message, 'log.txt', buttons=buttons.build_menu(1))


async def search_images():
    if not (query_list := config_dict['IMG_SEARCH']):
        return
    try:
        total_pages = config_dict['IMG_PAGE']
        base_url = "https://www.wallpaperflare.com/search"
        for query in query_list:
            query = query.strip().replace(" ", "+")
            for page in range(1, total_pages + 1):
                url = f"{base_url}?wallpaper={query}&width=1280&height=720&page={page}"
                r = rget(url)
                soup = BeautifulSoup(r.text, "html.parser")
                images = soup.select('img[data-src^="https://c4.wallpaperflare.com/wallpaper"]')
                if len(images) == 0:
                    LOGGER.info("Maybe Site is Blocked on your Server, Add Images Manually !!")
                for img in images:
                    img_url = img['data-src']
                    if img_url not in config_dict['IMAGES']:
                        config_dict['IMAGES'].append(img_url)
        if len(config_dict['IMAGES']) != 0:
            config_dict['STATUS_LIMIT'] = 2
        if DATABASE_URL:
            await DbManger().update_config({'IMAGES': config_dict['IMAGES'], 'STATUS_LIMIT': config_dict['STATUS_LIMIT']})
    except Exception as e:
        LOGGER.error(f"An error occurred: {e}")


async def bot_help(client, message):
    buttons = ButtonMaker()
    user_id = message.from_user.id
    buttons.ibutton(BotTheme('BASIC_BT'), f'wzmlx {user_id} guide basic')
    buttons.ibutton(BotTheme('USER_BT'), f'wzmlx {user_id} guide users')
    buttons.ibutton(BotTheme('MICS_BT'), f'wzmlx {user_id} guide miscs')
    buttons.ibutton(BotTheme('O_S_BT'), f'wzmlx {user_id} guide admin')
    buttons.ibutton(BotTheme('CLOSE_BT'), f'wzmlx {user_id} close')
    await sendMessage(message, BotTheme('HELP_HEADER'), buttons.build_menu(2))


async def restart_notification():
    now=datetime.now(timezone(config_dict['TIMEZONE']))
    if await aiopath.isfile(".restartmsg"):
        with open(".restartmsg") as f:
            chat_id, msg_id = map(int, f)
    else:
        chat_id, msg_id = 0, 0

    async def send_incompelete_task_message(cid, msg):
        try:
            if msg.startswith("⌬ <b><i>Restarted Successfully!</i></b>"):
                await bot.edit_message_text(chat_id=chat_id, message_id=msg_id, text=msg, disable_web_page_preview=True)
                await aioremove(".restartmsg")
            else:
                await bot.send_message(chat_id=cid, text=msg, disable_web_page_preview=True, disable_notification=True)
        except Exception as e:
            LOGGER.error(e)

    if INCOMPLETE_TASK_NOTIFIER and DATABASE_URL:
        if notifier_dict := await DbManger().get_incomplete_tasks():
            for cid, data in notifier_dict.items():
                msg = BotTheme('RESTART_SUCCESS', time=now.strftime('%I:%M:%S %p'), date=now.strftime('%d/%m/%y'), timz=config_dict['TIMEZONE'], version=get_version()) if cid == chat_id else BotTheme('RESTARTED')
                msg += "\n\n⌬ <b><i>Incomplete Tasks!</i></b>"
                for tag, links in data.items():
                    msg += f"\n➲ <b>User:</b> {tag}\n┖ <b>Tasks:</b>"
                    for index, link in enumerate(links, start=1):
                        msg_link, source = next(iter(link.items()))
                        msg += f" {index}. <a href='{source}'>S</a> ->  <a href='{msg_link}'>L</a> |"
                        if len(msg.encode()) > 4000:
                            await send_incompelete_task_message(cid, msg)
                            msg = ''
                if msg:
                    await send_incompelete_task_message(cid, msg)

    if await aiopath.isfile(".restartmsg"):
        try:
            await bot.edit_message_text(chat_id=chat_id, message_id=msg_id, text=BotTheme('RESTART_SUCCESS', time=now.strftime('%I:%M:%S %p'), date=now.strftime('%d/%m/%y'), timz=config_dict['TIMEZONE'], version=get_version()))
        except Exception as e:
            LOGGER.error(e)
        await aioremove(".restartmsg")


async def log_check():
    if config_dict['LEECH_LOG_ID']:
        for chat_id in config_dict['LEECH_LOG_ID'].split():
            chat_id, *topic_id = chat_id.split(":")
            try:
                try:
                    chat = await bot.get_chat(int(chat_id))
                except Exception:
                    LOGGER.error(f"Not Connected Chat ID : {chat_id}, Make sure the Bot is Added!")
                    continue
                if chat.type == ChatType.CHANNEL:
                    if not (await chat.get_member(bot.me.id)).privileges.can_post_messages:
                        LOGGER.error(f"Not Connected Chat ID : {chat_id}, Make the Bot is Admin in Channel to Connect!")
                        continue
                    if user and not (await chat.get_member(user.me.id)).privileges.can_post_messages:
                        LOGGER.error(f"Not Connected Chat ID : {chat_id}, Make the User is Admin in Channel to Connect!")
                        continue
                elif chat.type == ChatType.SUPERGROUP:
                    if not (await chat.get_member(bot.me.id)).status in [ChatMemberStatus.OWNER, ChatMemberStatus.ADMINISTRATOR]:
                        LOGGER.error(f"Not Connected Chat ID : {chat_id}, Make the Bot is Admin in Group to Connect!")
                        continue
                    if user and not (await chat.get_member(user.me.id)).status in [ChatMemberStatus.OWNER, ChatMemberStatus.ADMINISTRATOR]:
                        LOGGER.error(f"Not Connected Chat ID : {chat_id}, Make the User is Admin in Group to Connect!")
                        continue
                LOGGER.info(f"Connected Chat ID : {chat_id}")
            except Exception as e:
                LOGGER.error(f"Not Connected Chat ID : {chat_id}, ERROR: {e}")
    

async def main():
    await gather(start_cleanup(), torrent_search.initiate_search_tools(), restart_notification(), search_images(), set_commands(bot), log_check())
    await sync_to_async(start_aria2_listener, wait=False)
    
    bot.add_handler(MessageHandler(
        start, filters=command(BotCommands.StartCommand) & private))
    bot.add_handler(CallbackQueryHandler(
        token_callback, filters=regex(r'^pass')))
    bot.add_handler(MessageHandler(
        login, filters=command(BotCommands.LoginCommand) & private))
    bot.add_handler(MessageHandler(log, filters=command(
        BotCommands.LogCommand) & CustomFilters.owner))
    bot.add_handler(MessageHandler(restart, filters=command(
        BotCommands.RestartCommand) & CustomFilters.sudo))
    bot.add_handler(MessageHandler(ping, filters=command(
        BotCommands.PingCommand) & CustomFilters.authorized & ~CustomFilters.blacklisted))
    bot.add_handler(MessageHandler(telegraph, filters=command(
        BotCommands.TelegraphCommand) & CustomFilters.authorized & ~CustomFilters.blacklisted))
    bot.add_handler(MessageHandler(info, filters=command(
        BotCommands.InfoCommand) & CustomFilters.authorized & ~CustomFilters.blacklisted))
    bot.add_handler(MessageHandler(stickerid, filters=command(
        BotCommands.StickeridCommand) & CustomFilters.authorized & ~CustomFilters.blacklisted))
    bot.add_handler(MessageHandler(scraping, filters=command(
        BotCommands.ScrapingCommand) & CustomFilters.authorized & ~CustomFilters.blacklisted))
    bot.add_handler(MessageHandler(bot_help, filters=command(
        BotCommands.HelpCommand) & CustomFilters.authorized & ~CustomFilters.blacklisted))
    bot.add_handler(MessageHandler(stats, filters=command(
        BotCommands.StatsCommand) & CustomFilters.authorized & ~CustomFilters.blacklisted))
    LOGGER.info(f"WZML-X Bot [@{bot_name}] Started!")
    if user:
        LOGGER.info(f"WZ's User [@{user.me.username}] Ready!")
    signal(SIGINT, exit_clean_up)

async def stop_signals():
    if user:
        await gather(bot.stop(), user.stop())
    else:
        await bot.stop()


bot_run = bot.loop.run_until_complete
bot_run(main())
bot_run(idle())
bot_run(stop_signals())
