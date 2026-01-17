from datetime import datetime, timedelta
from typing import Dict, List, Optional
from dataclasses import dataclass, asdict
import pytz
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.date import DateTrigger
import openai

from config.settings import ai_config, scheduler_config
from utils.logger import get_logger
from modules.social_api import SocialMediaPublisher

logger = get_logger(__name__)

@dataclass
class ScheduledPost:
    """Запланированный пост"""
    id: str
    content: Dict
    scheduled_time: datetime
    platforms: List[str]
    status: str = "scheduled"  # scheduled, published, failed, cancelled
    job_id: Optional[str] = None

class AIContentScheduler:
    """AI Планировщик контента"""
    
    def __init__(self, business_info: Dict):
        """
        Инициализация планировщика
        
        Args:
            business_info: Информация о бизнесе
        """
        self.business_info = business_info
        self.scheduler = BackgroundScheduler(timezone=scheduler_config.TIMEZONE)
        self.scheduled_posts: Dict[str, ScheduledPost] = {}
        self.publisher = SocialMediaPublisher()
        
        openai.api_key = ai_config.OPENAI_API_KEY
        
        # Запускаем планировщик
        self.scheduler.start()
        
        logger.info("AI Планировщик инициализирован")
    
    def create_posting_schedule(
        self, 
        content_list: List[Dict],
        start_date: Optional[datetime] = None,
        posts_per_week: Optional[int] = None
    ) -> List[ScheduledPost]:
        """
        Создание расписания публикаций
        
        Args:
            content_list: Список сгенерированного контента
            start_date: Дата начала публикаций
            posts_per_week: Количество постов в неделю
            
        Returns:
            Список запланированных постов
        """
        if start_date is None:
            start_date = datetime.now(pytz.timezone(scheduler_config.TIMEZONE))
        
        if posts_per_week is None:
            posts_per_week = scheduler_config.DEFAULT_POSTS_PER_WEEK
        
        logger.info(f"Создание расписания для {len(content_list)} постов")
        
        # Используем AI для оптимального планирования
        optimal_schedule = self._generate_optimal_schedule(
            content_list, 
            start_date, 
            posts_per_week
        )
        
        scheduled_posts = []
        
        for schedule_item in optimal_schedule:
            # Определяем платформы для публикации
            platforms = self._select_platforms_for_content(schedule_item['content'])
            
            # Создаем запланированный пост
            post = ScheduledPost(
                id=self._generate_post_id(),
                content=schedule_item['content'],
                scheduled_time=schedule_item['datetime'],
                platforms=platforms
            )
            
            # Добавляем задачу в планировщик
            job = self.scheduler.add_job(
                func=self._publish_post,
                trigger=DateTrigger(run_date=post.scheduled_time),
                args=[post.id],
                id=post.id,
                replace_existing=True
            )
            
            post.job_id = job.id
            self.scheduled_posts[post.id] = post
            scheduled_posts.append(post)
            
            logger.info(
                f"Запланирован пост '{post.content.get('title', 'Без заголовка')}' "
                f"на {post.scheduled_time.strftime('%Y-%m-%d %H:%M')} "
                f"для платформ: {', '.join(platforms)}"
            )
        
        return scheduled_posts
    
    def _generate_optimal_schedule(
        self,
        content_list: List[Dict],
        start_date: datetime,
        posts_per_week: int
    ) -> List[Dict]:
        """Генерация оптимального расписания с помощью AI"""
        
        # Получаем лучшее время для постинга через AI
        best_times = self._get_best_posting_times()
        
        schedule = []
        current_date = start_date
        posts_this_week = 0
        content_index = 0
        
        while content_index < len(content_list):
            # Если превысили лимит постов за неделю, переходим на следующую неделю
            if posts_this_week >= posts_per_week:
                current_date = current_date + timedelta(days=7 - current_date.weekday())
                posts_this_week = 0
                continue
            
            content = content_list[content_index]
            
            # Выбираем оптимальное время из рекомендованных
            time_slot = best_times[posts_this_week % len(best_times)]
            
            # Формируем datetime
            scheduled_datetime = datetime.combine(
                current_date.date(),
                datetime.strptime(time_slot, "%H:%M").time()
            )
            scheduled_datetime = pytz.timezone(scheduler_config.TIMEZONE).localize(scheduled_datetime)
            
            # Проверяем, что время не в прошлом
            if scheduled_datetime < datetime.now(pytz.timezone(scheduler_config.TIMEZONE)):
                current_date = current_date + timedelta(days=1)
                continue
            
            schedule.append({
                'content': content,
                'datetime': scheduled_datetime
            })
            
            content_index += 1
            posts_this_week += 1
            current_date = current_date + timedelta(days=1)
        
        return schedule
    
    def _get_best_posting_times(self) -> List[str]:
        """Получение оптимального времени для постинга через AI"""
        
        prompt = f"""
        Определи оптимальное время для публикации постов в социальных сетях для следующего бизнеса:
        
        Тип бизнеса: {self.business_info.get('business_type', 'Не указан')}
        Целевая аудитория: {self.business_info.get('target_audience', 'Не указана')}
        Часовой пояс: {scheduler_config.TIMEZONE}
        
        Предложи {scheduler_config.DEFAULT_POSTS_PER_WEEK} оптимальных временных слотов для публикаций в неделю.
        Учитывай активность целевой аудитории.
        
        Ответь в формате JSON:
        {{
            "times": ["09:00", "13:00", "18:00", ...],
            "reasoning": "краткое объяснение"
        }}
        """
        
        try:
            response = openai.ChatCompletion.create(
                model=ai_config.MODEL_NAME,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.5,
                max_tokens=500
            )
            
            import json
            result = json.loads(response.choices[0].message.content)
            times = result.get('times', scheduler_config.POSTING_TIMES)
            
            logger.info(f"AI рекомендует время публикаций: {', '.join(times)}")
            logger.info(f"Обоснование: {result.get('reasoning', '')}")
            
            return times
            
        except Exception as e:
            logger.error(f"Ошибка получения оптимального времени: {e}")
            return scheduler_config.POSTING_TIMES
    
    def _select_platforms_for_content(self, content: Dict) -> List[str]:
        """Выбор платформ для публикации контента через AI"""
        
        # Доступные платформы из настроек бизнеса
        available_platforms = self.business_info.get('connected_platforms', [
            'vk', 'telegram', 'dzen'
        ])
        
        if not available_platforms:
            return ['vk']  # По умолчанию VK
        
        prompt = f"""
        Определи, на каких социальных сетях лучше опубликовать следующий контент:
        
        Заголовок: {content.get('title', '')}
        Текст: {content.get('text', '')[:200]}...
        Тип контента: {content.get('content_type', 'post')}
        
        Доступные платформы: {', '.join(available_platforms)}
        
        Учитывай:
        - Формат контента
        - Целевую аудиторию каждой платформы
        - Особенности контента
        
        Ответь в формате JSON:
        {{
            "platforms": ["vk", "telegram", ...],
            "reasoning": "объяснение выбора"
        }}
        """
        
        try:
            response = openai.ChatCompletion.create(
                model=ai_config.MODEL_NAME,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.3,
                max_tokens=300
            )
            
            import json
            result = json.loads(response.choices[0].message.content)
            platforms = result.get('platforms', available_platforms)
            
            # Фильтруем только доступные платформы
            platforms = [p for p in platforms if p in available_platforms]
            
            if not platforms:
                platforms = [available_platforms[0]]
            
            logger.info(f"Выбраны платформы для публикации: {', '.join(platforms)}")
            
            return platforms
            
        except Exception as e:
            logger.error(f"Ошибка выбора платформ: {e}")
            return [available_platforms[0]]
    
    def _publish_post(self, post_id: str):
        """Публикация поста (вызывается планировщиком)"""
        post = self.scheduled_posts.get(post_id)
        
        if not post:
            logger.error(f"Пост {post_id} не найден")
            return
        
        logger.info(f"Начало публикации поста: {post.content.get('title', 'Без заголовка')}")
        
        success = True
        failed_platforms = []
        
        for platform in post.platforms:
            try:
                result = self.publisher.publish(
                    platform=platform,
                    content=post.content,
                    business_info=self.business_info
                )
                
                if not result['success']:
                    failed_platforms.append(platform)
                    success = False
                    logger.error(f"Ошибка публикации в {platform}: {result.get('error', 'Unknown')}")
                else:
                    logger.info(f"✅ Успешно опубликовано в {platform}")
                    
            except Exception as e:
                logger.error(f"Исключение при публикации в {platform}: {e}")
                failed_platforms.append(platform)
                success = False
        
        # Обновляем статус поста
        if success:
            post.status = "published"
        else:
            post.status = "failed"
            logger.warning(f"Публикация не удалась для платформ: {', '.join(failed_platforms)}")
    
    def cancel_post(self, post_id: str) -> bool:
        """Отмена запланированного поста"""
        post = self.scheduled_posts.get(post_id)
        
        if not post:
            logger.warning(f"Пост {post_id} не найден")
            return False
        
        if post.status != "scheduled":
            logger.warning(f"Невозможно отменить пост {post_id} со статусом {post.status}")
            return False
        
        # Удаляем задачу из планировщика
        try:
            self.scheduler.remove_job(post.job_id)
            post.status = "cancelled"
            logger.info(f"Пост {post_id} отменен")
            return True
        except Exception as e:
            logger.error(f"Ошибка отмены поста: {e}")
            return False
    
    def reschedule_post(self, post_id: str, new_datetime: datetime) -> bool:
        """Перенос публикации на другое время"""
        post = self.scheduled_posts.get(post_id)
        
        if not post:
            return False
        
        # Удаляем старую задачу
        try:
            self.scheduler.remove_job(post.job_id)
        except:
            pass
        
        # Создаем новую задачу
        job = self.scheduler.add_job(
            func=self._publish_post,
            trigger=DateTrigger(run_date=new_datetime),
            args=[post.id],
            id=f"{post.id}_rescheduled",
            replace_existing=True
        )
        
        post.scheduled_time = new_datetime
        post.job_id = job.id
        
        logger.info(f"Пост {post_id} перенесен на {new_datetime.strftime('%Y-%m-%d %H:%M')}")
        
        return True
    
    def get_calendar(self, start_date: datetime, end_date: datetime) -> List[Dict]:
        """Получение календаря публикаций"""
        calendar = []
        
        for post in self.scheduled_posts.values():
            if start_date <= post.scheduled_time <= end_date:
                calendar.append({
                    'id': post.id,
                    'title': post.content.get('title', 'Без заголовка'),
                    'scheduled_time': post.scheduled_time.isoformat(),
                    'platforms': post.platforms,
                    'status': post.status
                })
        
        # Сортируем по времени
        calendar.sort(key=lambda x: x['scheduled_time'])
        
        return calendar
    
    def _generate_post_id(self) -> str:
        """Генерация уникального ID поста"""
        import uuid
        return f"post_{datetime.now().strftime('%Y%m%d')}_{uuid.uuid4().hex[:8]}"
    
    def shutdown(self):
        """Корректное завершение работы планировщика"""
        self.scheduler.shutdown()
        logger.info("Планировщик остановлен")