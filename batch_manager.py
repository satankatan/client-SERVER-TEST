import requests
import numpy as np
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
import time

class BatchManager:
    def __init__(self, server_urls):
        self.server_urls = server_urls
        self.current_server = 0
        self.completed_batches = 0
        self.total_batches = 0
    
    def get_next_server(self):
        """Round-robin распределение по серверам"""
        server = self.server_urls[self.current_server]
        self.current_server = (self.current_server + 1) % len(self.server_urls)
        return server
    
    def check_server_health(self, server_url):
        """УПРОЩЕННАЯ проверка - считаем сервер всегда доступным"""
        # ⭐ КЛЮЧЕВОЕ: Не проверяем глубоко, просто пытаемся отправить
        try:
            # Быстрый запрос без ожидания
            response = requests.get(f"{server_url}/health", timeout=2)
            return True
        except:
            # Даже если не ответил, пробуем отправить батч
            return True
    
    def send_batch_to_server(self, batch_data, server_url):
        """Отправка батча БЕЗ ожидания health-check"""
        try:
            # Подготовка данных
            serializable_data = {
                'start_row': batch_data['start_row'],
                'end_row': batch_data['end_row'],
                'lons_grid': batch_data['lons_grid'].tolist(),
                'lats_grid': batch_data['lats_grid'].tolist(), 
                'known_data': {
                    'lons': batch_data['known_data']['lons'].tolist(),
                    'lats': batch_data['known_data']['lats'].tolist(),
                    'max_values': batch_data['known_data']['max_values'].tolist(),
                    'mean_values': batch_data['known_data']['mean_values'].tolist()
                },
                'power': batch_data['power'],
                'polygon_mask': batch_data.get('polygon_mask', None)
            }
            
            if serializable_data['polygon_mask'] is not None:
                serializable_data['polygon_mask'] = serializable_data['polygon_mask'].tolist()
            
            # ⭐ ОТПРАВКА БЕЗ ПРЕДВАРИТЕЛЬНЫХ ПРОВЕРОК
            response = requests.post(
                f"{server_url}/process_batch",
                json=serializable_data,
                timeout=3600  # Долгий таймаут для вычислений
            )
            
            if response.status_code == 200:
                result = response.json()
                self.completed_batches += 1
                print(f"✅ [{self.completed_batches}/{self.total_batches}] {server_url}: rows {batch_data['start_row']}-{batch_data['end_row']}")
                
                results_array = np.array(result['results'], dtype=np.float32)
                return result['start_row'], results_array
            else:
                print(f"❌ {server_url}: Error {response.status_code} - {response.text}")
                return None
                
        except requests.exceptions.ConnectionError:
            print(f"🔌 {server_url}: Connection error")
            return None
        except requests.exceptions.Timeout:
            print(f"⏰ {server_url}: Timeout")
            return None
        except Exception as e:
            print(f"💥 {server_url}: Unexpected error: {e}")
            return None
    
    def distribute_batches(self, batches_data, max_workers=4):
        """Распределение батчей - ОДНОВРЕМЕННАЯ отправка"""
        self.total_batches = len(batches_data)
        self.completed_batches = 0
        
        print(f"🌐 Starting parallel distribution of {len(batches_data)} batches...")
        print(f"   ⚡ Max concurrent batches: {max_workers}")
        
        results = {}
        
        # ⭐ КЛЮЧЕВОЕ: Отправляем ВСЕ батчи ОДНОВРЕМЕННО
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_to_batch = {}
            
            for batch_data in batches_data:
                server_url = self.get_next_server()
                future = executor.submit(self.send_batch_to_server, batch_data, server_url)
                future_to_batch[future] = batch_data['start_row']
            
            # Собираем результаты по мере поступления
            completed = 0
            for future in as_completed(future_to_batch):
                start_row = future_to_batch[future]
                try:
                    result = future.result()
                    if result:
                        results[start_row] = result[1]
                        completed += 1
                        print(f"📊 Progress: {completed}/{self.total_batches} batches completed")
                except Exception as e:
                    print(f"💥 Exception for rows {start_row}: {e}")
        
        print(f"📈 Distribution complete: {len(results)}/{self.total_batches} successful")
        return results