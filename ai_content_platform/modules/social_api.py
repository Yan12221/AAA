import requests
from typing import Dict, Optional
from abc import ABC, abstractmethod

from config.settings import social_config
from utils.logger import get_logger

logger = get_logger(__name__)

class SocialMediaAPI(ABC):
    """Базовый класс для API социальных сетей"""
    
    @abstractmethod
    def publish(self, content: Dict, business_info: Dict) -> Dict:
        """Публикация контента"""
        pass

class VKontakteAPI(SocialMediaAPI):
    """API ВКонтакте"""
    
    def __init__(self):
        self.access_token = social_config.VK_ACCESS_TOKEN
        self.api_version = "5.131"
    
    def publish(self, content: Dict, business_info: Dict) -> Dict:
        """Публикация в VK"""
        try:
            group_id = business_info.get('vk_group_id')
            
            url = "https://api.vk.com/method/wall.post"
            params = {
                'access_token': self.access_token,
                'v': self.api_version,
                'owner_id': f"-{group_id}",
                'from_group': 1,
                'message': f"{content.get('title', '')}\n\n{content.get('text', '')}",
            }
            
            # Добавляем изображение, если есть
            if content.get('image_url'):
                # Загружаем фото на сервер VK
                photo = self._upload_photo(content['image_url'], group_id)
                if photo:
                    params['attachments'] = f"photo{photo['owner_id']}_{photo['id']}"
            
            response = requests.post(url, params=params)
            result = response.json()
            
            if 'error' in result:
                logger.error(f"VK API Error: {result['error']}")
                return {'success': False, 'error': result['error']}
            
            logger.info(f"✅ Пост опубликован в VK, ID: {result['response']['post_id']}")
            return {'success': True, 'post_id': result['response']['post_id']}
            
        except Exception as e:
            logger.error(f"Ошибка публикации в VK: {e}")
            return {'success': False, 'error': str(e)}
    
    def _upload_photo(self, image_url: str, group_id: str) -> Optional[Dict]:
        """Загрузка фото в VK"""
        # Упрощенная реализация
        # В реальности нужно:
        # 1. Получить upload URL
        # 2. Загрузить файл
        # 3. Сохранить фото
        pass

class TelegramAPI(SocialMediaAPI):
    """API Telegram"""
    
    def __init__(self):
        self.bot_token = social_config.TELEGRAM_BOT_TOKEN
    
    def publish(self, content: Dict, business_info: Dict) -> Dict:
        """Публикация в Telegram"""
        try:
            channel_id = business_info.get('telegram_channel_id')
            
            text = f"<b>{content.get('title', '')}</b>\n\n{content.get('text', '')}"
            
            url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
            
            if content.get('image_url'):
                url = f"https://api.telegram.org/bot{self.bot_token}/sendPhoto"
                data = {
                    'chat_id': channel_id,
                    'photo': content['image_url'],
                    'caption': text,
                    'parse_mode': 'HTML'
                }
            else:
                data = {
                    'chat_id': channel_id,
                    'text': text,
                    'parse_mode': 'HTML'
                }
            
            response = requests.post(url, json=data)
            result = response.json()
            
            if not result.get('ok'):
                logger.error(f"Telegram API Error: {result}")
                return {'success': False, 'error': result.get('description')}
            
            logger.info(f"✅ Пост опубликован в Telegram")
            return {'success': True, 'message_id': result['result']['message_id']}
            
        except Exception as e:
            logger.error(f"Ошибка публикации в Telegram: {e}")
            return {'success': False, 'error': str(e)}

# Добавьте аналогичные классы для других платформ...

class SocialMediaPublisher:
    """Универсальный публикатор для всех соцсетей"""
    
    def __init__(self):
        self.apis = {
            'vk': VKontakteAPI(),
            'telegram': TelegramAPI(),
            # 'dzen': DzenAPI(),
            # 'ok': OdnoklassnikiAPI(),
            # 'x': TwitterAPI(),
            # 'instagram': InstagramAPI(),
            # 'facebook': FacebookAPI(),
        }
    
    def publish(self, platform: str, content: Dict, business_info: Dict) -> Dict:
        """Публикация на выбранной платформе"""
        api = self.apis.get(platform)
        
        if not api:
            logger.error(f"API для платформы {platform} не найден")
            return {'success': False, 'error': f'Platform {platform} not supported'}
        
        return api.publish(content, business_info)