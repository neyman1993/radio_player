import requests
from typing import List, Dict, Any
import re
from datetime import datetime

class StationDeduplicator:
    @staticmethod
    def check_station_works(url: str) -> bool:
        """Быстрая проверка: отвечает ли поток (timeout 2 сек)"""
        if not url: return False
        try:
            # Запрашиваем только заголовки (stream=True), чтобы не качать музыку
            response = requests.get(url, timeout=2, stream=True)
            return response.status_code == 200
        except:
            return False

    @staticmethod
    def _normalize_name(name: str) -> str:
        name = name.lower()
        name = re.sub(r'\d+\.\d+', '', name)
        name = re.sub(r'\d+', '', name)
        for word in ["fm", "radio", "tv", "online", "broadcast", "digital"]:
            name = name.replace(word, "")
        name = re.sub(r'[^\w\s]', '', name)
        return "".join(name.split())

    @staticmethod
    def _get_station_score(station: Dict[str, Any]) -> int:
        """
        Здесь мы оцениваем 'вероятность' работы ссылки на основе данных API.
        Это нужно, чтобы выстроить дубликаты в очередь от лучшего к худшему.
        """
        score = 0
        url = station.get('url_resolved', station.get('url', '')).strip().lower()
        
        # 1. ДАННЫЕ ОТ СЕРВЕРА (Radio-Browser)
        if str(station.get('lastcheckok', '0')) == '1':
            score += 5000000 # Огромный приоритет рабочим по мнению сервера
        
        # 2. ПОПУЛЯРНОСТЬ (Clickcount)
        # Если 1000 человек нажали на кнопку, ссылка скорее всего рабочая
        clicks = int(station.get('clickcount', 0))
        score += (clicks * 100)

        # 3. ТЕХНИЧЕСКИЕ ШТРАФЫ (то, что мы выяснили про TGRT и Veten)
        if '.smil' in url or 'videoonly' in url:
            score -= 10000000 # Сразу в конец списка
            
        if url.endswith('.m3u') or url.endswith('.pls'):
            score -= 50000 # Плейлисты чуть менее надежны, чем прямые потоки
            
        # 4. КАЧЕСТВО (Bitrate)
        bitrate = int(station.get('bitrate', 0))
        score += bitrate

        # 5. СОВРЕМЕННОСТЬ
        if url.startswith('https'):
            score += 10000

        return score

    @staticmethod
    def remove_duplicates(stations: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if not stations:
            return []

        # Группируем все версии одной станции в списки
        # "Araz FM" -> [версия1, версия2, версия3]
        groups = {}
        for station in stations:
            name = station.get('name', '').strip()
            if not name: continue
            
            clean_name = StationDeduplicator._normalize_name(name)
            if not clean_name: clean_name = name.lower()
            
            if clean_name not in groups:
                groups[clean_name] = []
            groups[clean_name].append(station)

        final_list = []
        seen_urls = {}

        for clean_name, versions in groups.items():
            # Сортируем версии внутри группы: самая "перспективная" (по баллам) — первая
            versions.sort(key=lambda x: StationDeduplicator._get_station_score(x), reverse=True)
            
            best_version = None
            
            # Если версий несколько (дубликаты), мы можем проверить лучшую "вживую"
            if len(versions) > 1:
                for candidate in versions[:3]: # Проверяем только топ-3 варианта, чтобы не тормозить
                    url = candidate.get('url_resolved', '').strip()
                    # Если API говорит, что всё ОК, и ссылка не похожа на мусор — берем её
                    # Но если хочешь 100% точности, можно раскомментировать строку ниже:
                    # if StationDeduplicator.check_station_works(url): 
                    best_version = candidate
                    break
            else:
                best_version = versions[0]

            if not best_version:
                continue

            url = best_version.get('url_resolved', '').strip().lower()
            
            # Финальная проверка на уникальность URL (для разных брендов на одном потоке)
            if url not in seen_urls or seen_urls[url] != clean_name:
                seen_urls[url] = clean_name
                final_list.append(best_version)

        return final_list

    @staticmethod
    def process_stations_response(response_data: List[Dict[str, Any]], remove_duplicates: bool = False) -> List[Dict[str, Any]]:
        if not isinstance(response_data, list): return []
        if remove_duplicates:
            return StationDeduplicator.remove_duplicates(response_data)
        return response_data