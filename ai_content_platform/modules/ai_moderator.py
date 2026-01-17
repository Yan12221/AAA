import re
from typing import Dict, List, Tuple, Optional
from dataclasses import dataclass
import openai
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
import numpy as np
from datetime import datetime

from config.settings import ai_config, moderator_config
from utils.logger import get_logger

logger = get_logger(__name__)

@dataclass
class ModerationResult:
    """Результат модерации контента"""
    passed: bool
    score: float
    issues: List[str]
    suggestions: List[str]
    check_details: Dict[str, any]

class AIContentModerator:
    """AI Модератор контента"""
    
    def __init__(self, business_info: Dict):
        """
        Инициализация модератора
        
        Args:
            business_info: Информация о бизнесе с полями:
                - stop_words: список стоп-слов
                - brand_values: ценности бренда
                - target_audience: целевая аудитория
                - topics: основные темы
        """
        self.business_info = business_info
        self.stop_words = set(business_info.get('stop_words', []))
        self.brand_values = business_info.get('brand_values', [])
        self.target_topics = business_info.get('topics', [])
        self.published_content = []  # История опубликованного контента
        
        openai.api_key = ai_config.OPENAI_API_KEY
        
        logger.info("AI Модератор инициализирован")
    
    def moderate_content(self, content: Dict) -> ModerationResult:
        """
        Основная функция модерации контента
        
        Args:
            content: Словарь с полями:
                - text: текст поста
                - title: заголовок
                - image_prompt: промпт для изображения
                - topic: тема поста
                
        Returns:
            ModerationResult: результат проверки
        """
        logger.info(f"Начало модерации контента: {content.get('title', 'Без заголовка')}")
        
        issues = []
        suggestions = []
        scores = {}
        
        # 1. Проверка на стоп-слова
        stop_words_check = self._check_stop_words(content['text'])
        scores['stop_words'] = stop_words_check['score']
        if not stop_words_check['passed']:
            issues.extend(stop_words_check['issues'])
            suggestions.extend(stop_words_check['suggestions'])
        
        # 2. Проверка точности по теме
        topic_check = self._check_topic_relevance(content)
        scores['topic_relevance'] = topic_check['score']
        if not topic_check['passed']:
            issues.extend(topic_check['issues'])
            suggestions.extend(topic_check['suggestions'])
        
        # 3. Проверка соответствия бренду
        brand_check = self._check_brand_alignment(content)
        scores['brand_alignment'] = brand_check['score']
        if not brand_check['passed']:
            issues.extend(brand_check['issues'])
            suggestions.extend(brand_check['suggestions'])
        
        # 4. Проверка на дубликаты/похожие темы
        similarity_check = self._check_content_similarity(content)
        scores['uniqueness'] = similarity_check['score']
        if not similarity_check['passed']:
            issues.extend(similarity_check['issues'])
            suggestions.extend(similarity_check['suggestions'])
        
        # 5. Дополнительная AI проверка качества
        ai_quality_check = self._ai_quality_check(content)
        scores['ai_quality'] = ai_quality_check['score']
        if not ai_quality_check['passed']:
            issues.extend(ai_quality_check['issues'])
            suggestions.extend(ai_quality_check['suggestions'])
        
        # Общий результат
        overall_score = np.mean(list(scores.values()))
        passed = len(issues) == 0 and overall_score >= 0.7
        
        result = ModerationResult(
            passed=passed,
            score=overall_score,
            issues=issues,
            suggestions=suggestions,
            check_details=scores
        )
        
        logger.info(f"Модерация завершена. Результат: {'✅ Passed' if passed else '❌ Failed'}, Score: {overall_score:.2f}")
        
        return result
    
    def _check_stop_words(self, text: str) -> Dict:
        """Проверка на наличие стоп-слов"""
        found_stop_words = []
        text_lower = text.lower()
        
        for stop_word in self.stop_words:
            if re.search(r'\b' + re.escape(stop_word.lower()) + r'\b', text_lower):
                found_stop_words.append(stop_word)
        
        passed = len(found_stop_words) == 0
        
        return {
            'passed': passed,
            'score': 1.0 if passed else 0.0,
            'issues': [f"Обнаружено стоп-слово: '{word}'" for word in found_stop_words],
            'suggestions': ["Удалите или замените запрещенные слова"] if found_stop_words else []
        }
    
    def _check_topic_relevance(self, content: Dict) -> Dict:
        """Проверка релевантности теме бизнеса через AI"""
        prompt = f"""
        Оцени, насколько следующий контент соответствует теме бизнеса.
        
        Тема бизнеса: {', '.join(self.target_topics)}
        Целевая аудитория: {self.business_info.get('target_audience', 'Не указана')}
        
        Заголовок поста: {content.get('title', '')}
        Текст поста: {content.get('text', '')}
        
        Оцени релевантность от 0 до 1, где:
        - 1.0 = полностью соответствует теме
        - 0.5 = частично соответствует
        - 0.0 = не соответствует
        
        Ответь в формате JSON:
        {{
            "score": 0.0-1.0,
            "reasoning": "краткое объяснение",
            "suggestions": ["рекомендация 1", "рекомендация 2"]
        }}
        """
        
        try:
            response = openai.ChatCompletion.create(
                model=ai_config.MODEL_NAME,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.3,
                max_tokens=500
            )
            
            import json
            result = json.loads(response.choices[0].message.content)
            score = result.get('score', 0.0)
            
            passed = score >= moderator_config.MIN_TOPIC_SCORE
            
            return {
                'passed': passed,
                'score': score,
                'issues': [] if passed else [f"Низкая релевантность теме ({score:.2f}): {result.get('reasoning', '')}"],
                'suggestions': result.get('suggestions', []) if not passed else []
            }
            
        except Exception as e:
            logger.error(f"Ошибка проверки релевантности темы: {e}")
            return {
                'passed': True,  # По умолчанию пропускаем при ошибке
                'score': 0.5,
                'issues': [],
                'suggestions': []
            }
    
    def _check_brand_alignment(self, content: Dict) -> Dict:
        """Проверка соответствия ценностям бренда через AI"""
        prompt = f"""
        Оцени, насколько следующий контент соответствует ценностям и стилю бренда.
        
        Ценности бренда: {', '.join(self.brand_values)}
        Описание бизнеса: {self.business_info.get('description', 'Не указано')}
        
        Заголовок поста: {content.get('title', '')}
        Текст поста: {content.get('text', '')}
        
        Оцени соответствие от 0 до 1.
        
        Ответь в формате JSON:
        {{
            "score": 0.0-1.0,
            "reasoning": "краткое объяснение",
            "issues": ["проблема 1", "проблема 2"],
            "suggestions": ["рекомендация 1"]
        }}
        """
        
        try:
            response = openai.ChatCompletion.create(
                model=ai_config.MODEL_NAME,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.3,
                max_tokens=500
            )
            
            import json
            result = json.loads(response.choices[0].message.content)
            score = result.get('score', 0.0)
            
            passed = score >= moderator_config.MIN_BRAND_SCORE
            
            return {
                'passed': passed,
                'score': score,
                'issues': result.get('issues', []) if not passed else [],
                'suggestions': result.get('suggestions', []) if not passed else []
            }
            
        except Exception as e:
            logger.error(f"Ошибка проверки соответствия бренду: {e}")
            return {
                'passed': True,
                'score': 0.5,
                'issues': [],
                'suggestions': []
            }
    
    def _check_content_similarity(self, content: Dict) -> Dict:
        """Проверка на похожие уже использованные темы"""
        if not self.published_content:
            return {
                'passed': True,
                'score': 1.0,
                'issues': [],
                'suggestions': []
            }
        
        # Создаем текстовое представление контента
        current_text = f"{content.get('title', '')} {content.get('text', '')}"
        
        # Сравниваем с предыдущим контентом
        published_texts = [
            f"{p.get('title', '')} {p.get('text', '')}" 
            for p in self.published_content
        ]
        
        try:
            vectorizer = TfidfVectorizer()
            all_texts = published_texts + [current_text]
            tfidf_matrix = vectorizer.fit_transform(all_texts)
            
            # Вычисляем схожесть с последним документом (текущим)
            similarities = cosine_similarity(tfidf_matrix[-1], tfidf_matrix[:-1])[0]
            max_similarity = max(similarities) if len(similarities) > 0 else 0.0
            
            passed = max_similarity < moderator_config.SIMILARITY_THRESHOLD
            uniqueness_score = 1.0 - max_similarity
            
            issues = []
            suggestions = []
            
            if not passed:
                similar_idx = np.argmax(similarities)
                issues.append(
                    f"Контент слишком похож на уже опубликованный ({max_similarity:.2%} схожести)"
                )
                suggestions.append(
                    f"Попробуйте другую тему или подход к освещению"
                )
            
            return {
                'passed': passed,
                'score': uniqueness_score,
                'issues': issues,
                'suggestions': suggestions
            }
            
        except Exception as e:
            logger.error(f"Ошибка проверки уникальности: {e}")
            return {
                'passed': True,
                'score': 1.0,
                'issues': [],
                'suggestions': []
            }
    
    def _ai_quality_check(self, content: Dict) -> Dict:
        """Общая AI проверка качества контента"""
        prompt = f"""
        Проверь качество следующего контента для социальных сетей:
        
        Заголовок: {content.get('title', '')}
        Текст: {content.get('text', '')}
        
        Оцени по критериям:
        - Грамматика и стиль
        - Читаемость и структура
        - Привлекательность для аудитории
        - Призыв к действию (CTA)
        
        Ответь в формате JSON:
        {{
            "score": 0.0-1.0,
            "grammar_issues": ["ошибка 1"],
            "suggestions": ["улучшение 1", "улучшение 2"]
        }}
        """
        
        try:
            response = openai.ChatCompletion.create(
                model=ai_config.MODEL_NAME,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.3,
                max_tokens=500
            )
            
            import json
            result = json.loads(response.choices[0].message.content)
            score = result.get('score', 0.7)
            
            passed = score >= 0.6
            
            return {
                'passed': passed,
                'score': score,
                'issues': result.get('grammar_issues', []) if not passed else [],
                'suggestions': result.get('suggestions', []) if not passed else []
            }
            
        except Exception as e:
            logger.error(f"Ошибка AI проверки качества: {e}")
            return {
                'passed': True,
                'score': 0.7,
                'issues': [],
                'suggestions': []
            }
    
    def add_to_published(self, content: Dict):
        """Добавить контент в историю опубликованного"""
        content['published_at'] = datetime.now()
        self.published_content.append(content)
        logger.info(f"Контент добавлен в историю: {content.get('title', 'Без заголовка')}")
    
    def get_moderation_report(self, result: ModerationResult) -> str:
        """Генерация отчета о модерации"""
        report = f"""
        📊 ОТЧЕТ О МОДЕРАЦИИ КОНТЕНТА
        {'='*50}
        
        Статус: {'✅ ОДОБРЕНО' if result.passed else '❌ ОТКЛОНЕНО'}
        Общий балл: {result.score:.2%}
        
        Детальные оценки:
        {'-'*50}
        """
        
        for check_name, score in result.check_details.items():
            emoji = '✅' if score >= 0.7 else '⚠️' if score >= 0.5 else '❌'
            report += f"\n{emoji} {check_name}: {score:.2%}"
        
        if result.issues:
            report += f"\n\n❌ Обнаруженные проблемы:\n"
            for i, issue in enumerate(result.issues, 1):
                report += f"{i}. {issue}\n"
        
        if result.suggestions:
            report += f"\n💡 Рекомендации:\n"
            for i, suggestion in enumerate(result.suggestions, 1):
                report += f"{i}. {suggestion}\n"
        
        return report