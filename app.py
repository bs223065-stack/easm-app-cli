import requests
from bs4 import BeautifulSoup
import json
import boto3
from urllib.parse import urlparse
import re

class AdminLoginPageAnalyzer:
    def __init__(self, model_id):
        self.bedrock_runtime = boto3.client('bedrock-runtime', region_name='us-east-1')
        self.model_id = model_id
    
    def fetch_html(self, url):
        """URLからHTMLを取得"""
        try:
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
            }
            response = requests.get(url, headers=headers, timeout=10)
            response.raise_for_status()
            return response.text
        except requests.RequestException as e:
            raise Exception(f"HTMLの取得に失敗しました: {str(e)}")
    
    def extract_features(self, html, url):
        """HTMLから管理者ページの特徴を抽出"""
        soup = BeautifulSoup(html, 'html.parser')
        parsed_url = urlparse(url)
        
        features = {
            'url_info': {
                'full_url': url,
                'path': parsed_url.path,
                'domain': parsed_url.netloc
            },
            'title': soup.title.string.strip() if soup.title else '',
            'forms': [],
            'input_fields': [],
            'buttons': [],
            'links': [],
            'text_content': [],
            'meta_info': []
        }
        
        # フォーム情報
        for form in soup.find_all('form'):
            form_info = {
                'action': form.get('action', ''),
                'method': form.get('method', ''),
                'id': form.get('id', ''),
                'class': form.get('class', [])
            }
            features['forms'].append(form_info)
        
        # 入力フィールド
        for input_field in soup.find_all(['input', 'select', 'textarea']):
            field_info = {
                'type': input_field.get('type', ''),
                'name': input_field.get('name', ''),
                'id': input_field.get('id', ''),
                'placeholder': input_field.get('placeholder', ''),
                'class': input_field.get('class', [])
            }
            features['input_fields'].append(field_info)
        
        # ボタン
        for button in soup.find_all(['button', 'input[type="submit"]']):
            button_text = button.get_text(strip=True) or button.get('value', '')
            features['buttons'].append({
                'text': button_text,
                'type': button.get('type', ''),
                'class': button.get('class', [])
            })
        
        # リンク
        for link in soup.find_all('a'):
            link_text = link.get_text(strip=True)
            if link_text:  # 空でないリンクのみ
                features['links'].append({
                    'text': link_text,
                    'href': link.get('href', ''),
                    'class': link.get('class', [])
                })
        
        # 重要なテキストコンテンツ
        for elem in soup.find_all(['h1', 'h2', 'h3', 'p', 'div', 'span']):
            text = elem.get_text(strip=True)
            if text and len(text) > 3:  # 短すぎるテキストは除外
                features['text_content'].append(text)
        
        # メタ情報
        for meta in soup.find_all('meta'):
            if meta.get('name') or meta.get('property'):
                features['meta_info'].append({
                    'name': meta.get('name') or meta.get('property'),
                    'content': meta.get('content', '')
                })
        
        return features
    
    def analyze_with_claude(self, features):
        """Claudeに分析を依頼"""
        
        prompt = f"""
以下のWebページの情報を分析して、これが管理者用ログインページかどうかを判定してください。

【分析対象のページ情報】
URL: {features['url_info']['full_url']}
パス: {features['url_info']['path']}
タイトル: {features['title']}

フォーム: {json.dumps(features['forms'], ensure_ascii=False, indent=2)}
入力フィールド: {json.dumps(features['input_fields'], ensure_ascii=False, indent=2)}
ボタン: {json.dumps(features['buttons'], ensure_ascii=False, indent=2)}
リンク: {json.dumps(features['links'][:10], ensure_ascii=False, indent=2)}  # 最初の10個のみ
テキストコンテンツ（抜粋）: {json.dumps(features['text_content'][:20], ensure_ascii=False, indent=2)}

【判定基準】
管理者用ログインページの特徴:
1. URL: /admin/, /wp-admin/, /management/, /console/ などのパス
2. 新規登録ボタンがない
3. SNSログイン（Facebook、Google等）がない
4. 「管理者」「admin」「システム」「管理画面」などの文言
5. セキュリティ警告やアクセス制限の記載
6. バージョン情報やシステム情報の表示
7. 社員ID、管理者IDなどの業務的な入力項目
8. 「Dashboard」「Control Panel」等の管理系用語

【回答形式】
以下のJSON形式で回答してください:
{{
    "is_admin_login": true/false,
    "confidence": 0-100の数値,
    "reasoning": "判定理由の詳細説明",
    "detected_features": [
        "検出された管理者ページらしい特徴のリスト"
    ],
    "contradicting_features": [
        "一般ユーザー向けページらしい特徴のリスト"
    ]
}}
"""

        try:
            response = self.bedrock_runtime.invoke_model(
                modelId=self.model_id,
                contentType='application/json',
                accept='application/json',
                body=json.dumps({
                    "anthropic_version": "bedrock-2023-05-31",
                    "max_tokens": 1000,
                    "messages": [
                        {
                            "role": "user",
                            "content": prompt
                        }
                    ],
                    "temperature": 0.1
                })
            )
            
            response_body = json.loads(response['body'].read())
            content = response_body['content'][0]['text']
            
            # JSONレスポンスを抽出
            json_match = re.search(r'\{.*\}', content, re.DOTALL)
            if json_match:
                return json.loads(json_match.group())
            else:
                return {"error": "JSONレスポンスの解析に失敗", "raw_response": content}
                
        except Exception as e:
            return {"error": f"Claude分析エラー: {str(e)}"}
    
    def analyze_url(self, url):
        """URLを分析してメイン処理を実行"""
        try:
            print(f"🔍 URLを分析中: {url}")
            
            # HTMLを取得
            html = self.fetch_html(url)
            print("✅ HTML取得完了")
            
            # 特徴抽出
            features = self.extract_features(html, url)
            print("✅ 特徴抽出完了")
            
            # Claude分析
            print("🤖 Claude分析中...")
            result = self.analyze_with_claude(features)
            
            return {
                'url': url,
                'features': features,
                'analysis': result
            }
            
        except Exception as e:
            return {
                'url': url,
                'error': str(e)
            }

def main():
    # アナライザーを初期化
    model_id = "arn:aws:bedrock:us-east-1:885268411498:inference-profile/us.anthropic.claude-sonnet-4-20250514-v1:0"
    analyzer = AdminLoginPageAnalyzer(model_id)
    
    # テスト用URL（実際のURLに置き換えてください）
    test_urls = [
        "http://localhost:8000/ekaku.html",  
    ]
    
    # 分析実行
    for url in test_urls:
        print(f"\n{'='*80}")
        result = analyzer.analyze_url(url)
        
        if 'error' in result:
            print(f"❌ エラー: {result['error']}")
            continue
        
        analysis = result['analysis']
        
        if 'error' in analysis:
            print(f"❌ 分析エラー: {analysis['error']}")
            continue
        
        # 結果表示
        print(f"📊 分析結果:")
        print(f"   管理者用ページ: {'✅ YES' if analysis['is_admin_login'] else '❌ NO'}")
        print(f"   信頼度: {analysis['confidence']}%")
        print(f"   理由: {analysis['reasoning']}")
        
        if analysis['detected_features']:
            print(f"   🎯 管理者ページの特徴:")
            for feature in analysis['detected_features']:
                print(f"      • {feature}")
        
        if analysis['contradicting_features']:
            print(f"   ⚠️  一般向けページの特徴:")
            for feature in analysis['contradicting_features']:
                print(f"      • {feature}")

if __name__ == "__main__":
    main()
