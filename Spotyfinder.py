import asyncio
import os
import re
from aiogram import Bot, Dispatcher, types
from aiogram.filters import Command
from aiogram.utils.keyboard import InlineKeyboardBuilder
import aiohttp
import yt_dlp
from pydub import AudioSegment

# Настройки
TOKEN = "ваш токен"
bot = Bot(token=TOKEN)
dp = Dispatcher()

search_cache = {}

YTDL_OPTIONS = {
    'format': 'bestaudio/best',
    'noplaylist': True,
    'quiet': True,
    'no_warnings': True,
    'nocheckcertificate': True,
    'outtmpl': '%(id)s.%(ext)s',  # Временный файл сохраняется по ID
}

def clean_filename(name: str) -> str:
    return re.sub(r'[\\/*?:"<>|]', "", name)

def convert_to_mp3(input_path: str, output_path: str):
    try:
        audio = AudioSegment.from_file(input_path)
        audio.export(output_path, format="mp3", bitrate="192k")
        return True
    except Exception as e:
        print(f"Ошибка конвертации Pydub: {e}")
        return False

async def async_music_search(query: str):
    url = f"https://api.deezer.com/search?q={query}"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url) as response:
                if response.status == 200:
                    data = await response.json()
                    results = []
                    if data and "data" in data:
                        for track in data["data"][:10]:
                            results.append({
                                'title': f"{track.get('artist', {}).get('name')} - {track.get('title')}",
                                'duration': track.get('duration', 0),
                                'search_query': f"{track.get('artist', {}).get('name')} {track.get('title')} audio"
                            })
                    return results
    except Exception as e:
        print(f"Ошибка поиска: {e}")
    return []

def sync_youtube_download(search_query: str, expected_title: str):
    try:
        with yt_dlp.YoutubeDL(YTDL_OPTIONS) as ydl:
            info = ydl.extract_info(f"ytsearch10:{search_query}", download=True)
            
            if 'entries' in info and len(info['entries']) > 0:
                entry = info['entries'][0]
                video_id = entry.get('id')
                ext = entry.get('ext', 'webm')
                
                temp_raw_file = f"{video_id}.{ext}"
                
                if os.path.exists(temp_raw_file):
                    safe_title = clean_filename(expected_title)
                    final_mp3_file = f"{safe_title}.mp3"
                    
                    success = convert_to_mp3(temp_raw_file, final_mp3_file)
                    
                    os.remove(temp_raw_file)
                    
                    if success and os.path.exists(final_mp3_file):
                        return final_mp3_file
            return None
    except Exception as e:
        print(f"Ошибка в процессе скачивания/конвертации: {e}")
        return None


@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    await message.answer('Для поиска музыки напишите: /search название_трека')

@dp.message(Command("search"))
async def cmd_search(message: types.Message):
    query = message.text.replace("/search", "").strip()
    
    if not query:
        await message.answer("Пожалуйста, укажите название трека после команды /search")
        return

    processing_msg = await message.answer("Ищу трек в глобальной базе данных...")
    
    try:
        results = await async_music_search(query)

        if not results:
            await processing_msg.edit_text("Ничего не найдено.")
            return

        builder = InlineKeyboardBuilder()
        user_id = message.from_user.id
        search_cache[user_id] = results

        for index, song in enumerate(results):
            duration_min = song["duration"] // 60
            duration_sec = song["duration"] % 60
            
            title = song['title']
            if len(title) > 45:
                title = title[:42] + "..."
                
            button_text = f"{title} ({duration_min}:{duration_sec:02d})"
            builder.button(text=button_text, callback_data=f"track_{index}")
        
        builder.adjust(1)
        await message.answer("Вот что удалось найти. Выберите трек:", reply_markup=builder.as_markup())
        await bot.delete_message(chat_id=message.chat.id, message_id=processing_msg.message_id)

    except Exception as e:
        await processing_msg.edit_text("Ошибка при поиске.")
        print(f"Ошибка в блоке /search: {e}")

@dp.callback_query(lambda c: c.data.startswith('track_'))
async def process_track_choice(callback_query: types.CallbackQuery):
    user_id = callback_query.from_user.id
    track_index = int(callback_query.data.split("_")[1])

    if user_id not in search_cache or track_index >= len(search_cache[user_id]):
        await callback_query.answer("Результаты поиска устарели. Сделайте поиск заново.", show_alert=True)
        return

    await callback_query.answer()
    
    selected_song = search_cache[user_id][track_index]
    status_msg = await bot.send_message(callback_query.message.chat.id, f"Скачиваю: {selected_song['title']}...")

    try:
        loop = asyncio.get_running_loop()
        file_path = await loop.run_in_executor(
            None, sync_youtube_download, selected_song["search_query"], selected_song["title"]
        )
        
        if file_path and os.path.exists(file_path):
            audio = types.FSInputFile(file_path)
            await bot.send_audio(chat_id=callback_query.message.chat.id, audio=audio)
            
            try:
                os.remove(file_path)  
            except Exception as re:
                print(f"Не удалось удалить файл: {re}")
                
            await bot.send_message(callback_query.message.chat.id, "Готово!")
        else:
            await bot.send_message(callback_query.message.chat.id, "Не удалось конвертировать трек в MP3.")

        await bot.delete_message(chat_id=callback_query.message.chat.id, message_id=status_msg.message_id)
        await bot.delete_message(chat_id=callback_query.message.chat.id, message_id=callback_query.message.message_id)

    except Exception as e:
        await bot.send_message(callback_query.message.chat.id, "Произошла ошибка при обработке.")
        print(f"Ошибка в блоке скачивания: {e}")

async def main():
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())