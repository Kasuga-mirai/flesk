from flask import Flask, render_template, request, redirect,jsonify,session,url_for,send_from_directory
import base64
import io
from PIL import Image
import sqlite3
from dotenv import load_dotenv

import pickle
import json
import os
import uuid
from flask import send_from_directory
from PIL import Image
from pillow_heif import register_heif_opener
import requests

register_heif_opener()
load_dotenv()

from datetime import timedelta
from functools import wraps

from flask_wtf.csrf import CSRFProtect
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

from werkzeug.security import check_password_hash

import zipfile
import tempfile
import shutil
from datetime import datetime
from flask_wtf.csrf import generate_csrf


app = Flask(__name__)


# =========================
# データ保存先の設定
# =========================

# Renderでは /var/data
# ローカルでは現在のフォルダ
DATA_DIR = os.environ.get("DATA_DIR", ".")

os.makedirs(DATA_DIR, exist_ok=True)

# データベース
MAP_DB = os.path.join(DATA_DIR, "map.db")
COUNTER_DB = os.path.join(DATA_DIR, "counter.db")

# 投稿画像
MAP_IMAGES_DIR = os.path.join(DATA_DIR, "map_images")
os.makedirs(MAP_IMAGES_DIR, exist_ok=True)

# 掲示板
BOARD_FILE = os.path.join(DATA_DIR, "board.txt")


# =========================
# 環境変数
# =========================

SECRET_KEY = os.environ.get("SECRET_KEY")
ADMIN_PASSWORD_HASH = os.environ.get("ADMIN_PASSWORD_HASH")

if not SECRET_KEY:
    raise RuntimeError("SECRET_KEYが設定されていません")

if not ADMIN_PASSWORD_HASH:
    raise RuntimeError("ADMIN_PASSWORD_HASHが設定されていません")

app.secret_key = SECRET_KEY

# =========================
# セッション設定
# =========================

app.config.update(

    SESSION_COOKIE_SECURE=True,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",

    PERMANENT_SESSION_LIFETIME=timedelta(minutes=30)

)

# =========================
# CSRF対策
# =========================

csrf = CSRFProtect(app)

# =========================
# ログイン試行回数制限
# =========================

limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=[],
    storage_uri="memory://"
)


# =========================
# Discord投稿通知
# =========================

def notify_discord_post(post_id, character, condition, number, comment):

    webhook_url = os.environ.get("DISCORD_WEBHOOK_URL")

    if not webhook_url:
        app.logger.warning("Discord Webhook URLが未設定です")
        return

    character_names = {
        "A": "未来",
        "B": "静香",
        "C": "翼",
        "D": "百合子",
    }

    condition_names = {
        "X": "グラスタ",
        "Y": "アクスタ",
        "Z": "ギフ",
        "ZA": "ミニ",
        "ZB": "タピ",
        "ZC": "その他",
    }

    number_names = {
        "1": "LV",
        "2": "風景",
        "3": "めし",
        "4": "おでかけ",
        "5": "その他",
    }

    payload = {
        "embeds": [{
            "title": "📸 新しい投稿がありました！",
            "description": f"投稿ID：#{post_id}",
            "color": 16758596,
            "fields": [
                {
                    "name": "キャラクター",
                    "value": character_names.get(
                        character, character or "未設定"
                    ),
                    "inline": True
                },
                {
                    "name": "状態",
                    "value": condition_names.get(
                        condition, condition or "未設定"
                    ),
                    "inline": True
                },
                {
                    "name": "番号",
                    "value": number_names.get(
                        str(number), str(number or "未設定")
                    ),
                    "inline": True
                },
                {
                    "name": "コメント",
                    "value": (comment or "コメントなし")[:500],
                    "inline": False
                }
            ],
            "footer": {
                "text": "ステータス：未承認"
            }
        }],
        "allowed_mentions": {
            "parse": []
        }
    }

    try:
        response = requests.post(
            webhook_url,
            json=payload,
            timeout=5
        )
        response.raise_for_status()

        app.logger.info(
            "Discord通知成功: 投稿ID=%s", post_id
        )

    except requests.RequestException:
        # 通知が失敗しても投稿自体は成功扱いにする
        app.logger.exception(
            "Discord通知に失敗しました: 投稿ID=%s", post_id
        )


@app.route("/")
def index():

    return render_template(
        "index.html",
        messages=[]
    )

with open("model.pkl", "rb") as f:
    model, starts = pickle.load(f)

def generate_sentence(markov, starts, order=2):
    import random

    start = random.choice(starts)
    sentence = list(start)

    while True:
        key = tuple(sentence[-order:])
        if key not in markov:
            break

        next_word = random.choice(markov[key])
        sentence.append(next_word)

        if len(sentence) > 100:
            break

    return "未来「" + "".join(sentence) + "」"

@app.route("/markov")
@app.route("/markov")
def markov():
    return generate_sentence(model, starts)



@app.route("/cnn")
def cnn_page():
    return render_template("cnn.html")

@app.route("/nenpyo")
def kawaii_page():
    return render_template("sugoi.html")

@app.route("/markoving")
def markov_page():
    return render_template("markov.html")

@app.route("/song")
def song_page():
    return render_template("song.html")

@app.route("/map")
def map_page():

    conn = sqlite3.connect(MAP_DB)
    conn.row_factory = sqlite3.Row

    rows = conn.execute("""
        SELECT *
        FROM posts
        WHERE status = 'approved'
        ORDER BY created_at DESC
    """).fetchall()

    # sqlite3.Row → 普通の辞書に変換
    posts = [dict(row) for row in rows]

    conn.close()

    return render_template("map.html", posts=posts)

@app.route("/count")
def count():

    conn = sqlite3.connect(COUNTER_DB)
    c = conn.cursor()

    # 現在値取得
    c.execute(
        "SELECT count FROM counter WHERE id=1"
    )

    n = c.fetchone()[0]

    # +1
    n += 1

    # 更新
    c.execute(
        "UPDATE counter SET count=? WHERE id=1",
        (n,)
    )

    conn.commit()
    conn.close()

    return str(n)

@app.route("/get_count")
def get_count():

    conn = sqlite3.connect(COUNTER_DB)
    c = conn.cursor()

    c.execute(
        "SELECT count FROM counter WHERE id=1"
    )

    n = c.fetchone()[0]

    conn.close()

    return str(n)

messages = []




import random

def load_songs():

    with open("songs.json", "r", encoding="utf-8") as f:
        return json.load(f)


@app.route("/random_song_api")
def random_song_api():

    songs = load_songs()

    song = random.choice(songs)

    return jsonify(song)



@app.errorhandler(404)
def page_not_found(e):
    return render_template("mogami.html"), 404






# =========================
# 地図投稿用データベース
# =========================

def init_map_db():
    conn = sqlite3.connect(MAP_DB)
    c = conn.cursor()

    c.execute("""
        CREATE TABLE IF NOT EXISTS posts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,

            image_filename TEXT,
            latitude REAL,
            longitude REAL,

            character TEXT,
            condition TEXT,
            number INTEGER,

            comment TEXT,

            status TEXT DEFAULT 'pending',

            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    conn.commit()
    conn.close()


init_map_db()

# =========================
# カウンターDB初期化
# =========================

def init_counter_db():

    conn = sqlite3.connect(COUNTER_DB)
    c = conn.cursor()

    c.execute("""
        CREATE TABLE IF NOT EXISTS counter (
            id INTEGER PRIMARY KEY,
            count INTEGER NOT NULL DEFAULT 0
        )
    """)

    c.execute("""
        INSERT OR IGNORE INTO counter (id, count)
        VALUES (1, 0)
    """)

    conn.commit()
    conn.close()


init_counter_db()

@app.route("/map_upload", methods=["GET", "POST"])
def map_upload():

    # =========================
    # 投稿された場合
    # =========================
    if request.method == "POST":

        # -------------------------
        # 画像
        # -------------------------
        image = request.files.get("image")

        if image is None or image.filename == "":
            return "画像が選択されていません!! "

        # -------------------------
        # フォームの値
        # -------------------------
        latitude = request.form.get("latitude")
        longitude = request.form.get("longitude")
        if not latitude or not longitude:
            return "場所が選択されていません!!"

        character = request.form.get("character")
        condition = request.form.get("condition")
        number = request.form.get("number")

        comment = request.form.get("comment")



# =========================
# 画像を保存（メタデータを引き継がない）
# =========================

        import os
        from PIL import Image, ImageOps

        os.makedirs(MAP_IMAGES_DIR, exist_ok=True)

        # 保存するファイル名
        filename = f"{uuid.uuid4().hex}.jpg"
        save_path = os.path.join(MAP_IMAGES_DIR, filename)

        # 画像を開く
        with Image.open(image) as img:

            # スマホ写真の回転情報を画素に反映
            img = ImageOps.exif_transpose(img)

            # 長辺を最大1500pxに縮小
            max_size = 1500
            img.thumbnail((max_size, max_size))

            # 画素データだけを新しいRGB画像にコピー
            clean_img = Image.new("RGB", img.size)
            clean_img.paste(img.convert("RGB"))

            # EXIFなどの元メタデータを渡さず保存
            clean_img.save(
                save_path,
                format="JPEG",
                quality=90,
                optimize=True
            )

            clean_img.close()


        # =========================
        # DBに保存
        # =========================

        conn = sqlite3.connect(MAP_DB)
        c = conn.cursor()

        c.execute("""
            INSERT INTO posts (
                image_filename,
      
                latitude,
                longitude,
                character,
                condition,
                number,
                comment,
                status
            )
            VALUES (?,  ?, ?, ?, ?, ?, ?, ?)
        """, (
            filename,

            latitude,
            longitude,
            character,
            condition,
            number,
            comment,
            "pending"
        ))

        conn.commit()

        # 今回登録した投稿IDを取得
        post_id = c.lastrowid

        conn.close()

        # =========================
        # Discordに投稿通知
        # =========================

        notify_discord_post(
            post_id=post_id,
            character=character,
            condition=condition,
            number=number,
            comment=comment
        )



        # =========================
        # 投稿完了
        # =========================

        return """
<!DOCTYPE html>
<html lang="ja">
<head>
    <meta charset="UTF-8">

    <title>投稿完了!</title>

    <style>
        body {
            margin: 0;
            padding: 40px 20px;

            background: #fff7fc;

            font-family:
                "Hiragino Kaku Gothic ProN",
                "Yu Gothic",
                sans-serif;

            text-align: center;
        }

        .complete-container {
            max-width: 600px;
            margin: 50px auto;

            padding: 40px 25px;

            background: white;

            border-radius: 20px;

            box-shadow:
                0 5px 20px rgba(0, 0, 0, 0.08);
        }

        h2 {
            margin-bottom: 20px;
            font-size: 28px;
        }

        .message {
            margin-bottom: 35px;
            line-height: 1.8;
        }

        .button {
            display: block;

            width: 80%;
            max-width: 350px;

            margin: 15px auto;
            padding: 14px;

            border-radius: 0px;

            text-decoration: none;

            font-size: 17px;
            font-weight: bold;

            background: #ffb6d9;
            color: white;

            box-shadow: 0 3px 8px rgba(0, 0, 0, 0.1);

            transition: 0.2s;
        }

        .button:hover {
            transform: translateY(-2px);
            opacity: 0.9;
        }

        .map-button {
            background: #8fd3c7;
        }
    </style>
</head>

<body>

<div class="complete-container">

    <h2>投稿ありがとうございました∫๑'ヮ')ƪ♪♪</h2>

    <p class="message">
        投稿を受け付けました！<br>
        確認後、マップに反映されます♪
    </p>

    <a href="/map_upload" class="button">
        もう一度投稿する∫๑'ヮ')ƪ
    </a>

    <a href="/map" class="button map-button">
        マップを見る∫๑'ヮ')ƪ
    </a>
        <a href="/" class="top-button">
        ← トップに戻る
    </a>

</div>

</body>
</html>


        """


    # =========================
    # 普通にページを開いた場合
    # =========================

    return render_template("map_upload.html")

# =========================
# 管理者認証
# =========================

def admin_required(f):

    @wraps(f)
    def decorated_function(*args, **kwargs):

        if not session.get("admin_logged_in"):
            return redirect(url_for("admin_login"))

        return f(*args, **kwargs)

    return decorated_function



@app.route("/admin/login", methods=["GET", "POST"])
@limiter.limit("5 per minute", methods=["POST"])
def admin_login():

    if request.method == "POST":

        password = request.form.get("password", "")

        if check_password_hash(
            ADMIN_PASSWORD_HASH,
            password
        ):

            # 古いセッションを破棄
            session.clear()

            # ログイン状態を保存
            session["admin_logged_in"] = True

            # セッション期限を有効化
            session.permanent = True

            return redirect(url_for("admin"))

        else:

            return render_template(
                "admin_login.html",
                error="パスワードが違います"
            )

    return render_template("admin_login.html")


@app.route("/admin")
@admin_required
def admin():

    conn = sqlite3.connect(MAP_DB)
    conn.row_factory = sqlite3.Row

    posts = conn.execute("""
        SELECT *
        FROM posts
        ORDER BY created_at DESC
    """).fetchall()

    conn.close()

    return render_template(
        "admin.html",
        posts=posts
    )

@app.route("/admin/approve/<int:post_id>", methods=["POST"])
@admin_required
def admin_approve(post_id):


    conn = sqlite3.connect(MAP_DB)

    conn.execute("""
        UPDATE posts
        SET status = 'approved'
        WHERE id = ?
    """, (post_id,))

    conn.commit()
    conn.close()

    return redirect(
        url_for("admin")
    )

@app.route("/admin/delete/<int:post_id>", methods=["POST"])
@admin_required
def admin_delete(post_id):


    conn =sqlite3.connect(MAP_DB)

    # 画像ファイル名を取得
    row = conn.execute("""
        SELECT image_filename
        FROM posts
        WHERE id = ?
    """, (post_id,)).fetchone()

    # DBから削除
    conn.execute("""
        DELETE FROM posts
        WHERE id = ?
    """, (post_id,))

    conn.commit()
    conn.close()

    # 画像も削除
    if row:
        filename = os.path.basename(row[0])

        image_path = os.path.join(
            MAP_IMAGES_DIR,
            filename
        )

        if os.path.exists(image_path):
            os.remove(image_path)

    return redirect(
        url_for("admin")
    )

@app.route("/admin/edit/<int:post_id>", methods=["POST"])
@admin_required
def admin_edit(post_id):


    character = request.form.get("character")
    condition = request.form.get("condition")
    number = request.form.get("number")
    latitude = request.form.get("latitude")
    longitude = request.form.get("longitude")
    comment = request.form.get("comment")

    conn = sqlite3.connect(MAP_DB)

    conn.execute("""
        UPDATE posts
        SET
            character = ?,
            condition = ?,
            number = ?,
            latitude = ?,
            longitude = ?,
            comment = ?
        WHERE id = ?
    """, (
        character,
        condition,
        number,
        latitude,
        longitude,
        comment,
        post_id
    ))

    conn.commit()
    conn.close()

    return redirect(
        url_for("admin")
    )



@app.route("/admin/logout", methods=["POST"])
@admin_required
def admin_logout():

    session.clear()

    return redirect(url_for("admin_login"))

@app.route("/admin/image/<path:filename>")
def admin_image(filename):

    if not session.get("admin_logged_in"):
        return redirect(
            url_for("admin_login")
        )

    return send_from_directory(
        MAP_IMAGES_DIR,
        filename
    )


@app.route("/map_images/<path:filename>")
def map_image(filename):
    return send_from_directory(
    MAP_IMAGES_DIR,
    filename
)



@app.route("/admin/migrate", methods=["GET", "POST"])
@admin_required
def admin_migrate():

    if request.method == "GET":
        token = generate_csrf()

        return f"""
        <!DOCTYPE html>
        <html lang="ja">
        <head>
            <meta charset="UTF-8">
            <title>データ移行</title>
        </head>
        <body style="font-family:sans-serif; padding:30px;">
            <h2>マップデータ移行</h2>
            <p>map.db と map_images を含むZIPを選択してください。</p>

            <form method="POST" enctype="multipart/form-data">
                <input type="hidden" name="csrf_token" value="{token}">
                <input type="file" name="archive" accept=".zip" required>
                <br><br>
                <button type="submit">アップロードして移行</button>
            </form>
        </body>
        </html>
        """

    uploaded = request.files.get("archive")

    if not uploaded or not uploaded.filename:
        return "ファイルが選択されていません", 400

    if not uploaded.filename.lower().endswith(".zip"):
        return "ZIPファイルを選択してください", 400

    if request.content_length and request.content_length > 200 * 1024 * 1024:
        return "ファイルサイズが200MBを超えています", 413

    stage_dir = None
    backup_dir = None
    db_replaced = False
    images_replaced = False

    try:
        # 一時展開場所を作成
        stage_dir = tempfile.mkdtemp(
            prefix=".migration_",
            dir=DATA_DIR
        )

        stage_db = os.path.join(stage_dir, "map.db")
        stage_images = os.path.join(stage_dir, "map_images")

        os.makedirs(stage_images)

        # ZIPの内容を安全に検証・展開
        with zipfile.ZipFile(uploaded.stream, "r") as zf:

            names = []
            image_count = 0

            for info in zf.infolist():

                name = info.filename.replace("\\", "/")

                if "\\" in name or name.startswith("/"):
                    raise ValueError(f"不正なファイルパスです: {name!r}")

                if ".." in name.split("/"):
                    raise ValueError(f"不正なファイルパスです: {name!r}")

                if (info.external_attr >> 16) & 0o170000 == 0o120000:
                    raise ValueError("シンボリックリンクは許可されません")

                if info.is_dir():
                    if name.rstrip("/") != "map_images":
                        raise ValueError("想定外のフォルダがあります")
                    continue

                if name == "map.db":
                    if "map.db" in names:
                        raise ValueError("map.dbが重複しています")
                    names.append("map.db")

                    with zf.open(info) as src, open(stage_db, "wb") as dst:
                        shutil.copyfileobj(src, dst)

                elif name.startswith("map_images/"):
                    filename = name[len("map_images/"):]

                    if not filename or "/" in filename:
                        raise ValueError("画像フォルダの構造が不正です")

                    if not filename.lower().endswith(
                        (".jpg", ".jpeg", ".png", ".webp")
                    ):
                        raise ValueError("許可されていない画像形式です")

                    image_count += 1

                    if image_count > 10000:
                        raise ValueError("画像数が上限を超えています")

                    target = os.path.join(stage_images, filename)

                    with zf.open(info) as src, open(target, "wb") as dst:
                        shutil.copyfileobj(src, dst)

                else:
                    raise ValueError("ZIPに想定外のファイルがあります")

            if "map.db" not in names:
                raise ValueError("map.dbが見つかりません")

        # SQLiteデータベースの正常性確認
        conn = sqlite3.connect(stage_db)

        try:
            result = conn.execute("PRAGMA integrity_check").fetchone()

            if not result or result[0] != "ok":
                raise ValueError("map.dbの整合性チェックに失敗しました")

            tables = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()

            if not any(row[0] == "posts" for row in tables):
                raise ValueError("postsテーブルがありません")

        finally:
            conn.close()

        # 既存データをバックアップ
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

        backup_dir = os.path.join(
            DATA_DIR,
            f"migration_backup_{timestamp}"
        )

        os.makedirs(backup_dir)

        if os.path.exists(MAP_DB):
            shutil.copy2(
                MAP_DB,
                os.path.join(backup_dir, "map.db")
            )

        if os.path.exists(MAP_IMAGES_DIR):
            shutil.copytree(
                MAP_IMAGES_DIR,
                os.path.join(backup_dir, "map_images")
            )

        # 新しいデータに置き換える
        os.replace(stage_db, MAP_DB)
        db_replaced = True

        images_replaced = True

        if os.path.exists(MAP_IMAGES_DIR):
            shutil.rmtree(MAP_IMAGES_DIR)

        os.replace(stage_images, MAP_IMAGES_DIR)

        return f"""
        <h2>移行成功！</h2>
        <p>map.db と画像 {image_count} 件を配置しました。</p>
        <p>バックアップ先：{backup_dir}</p>
        <a href="/map">マップを確認する</a>
        """

    except Exception as e:

        # 失敗した場合はバックアップから復元
        try:
            if backup_dir and os.path.isdir(backup_dir):

                backup_db = os.path.join(backup_dir, "map.db")
                backup_images = os.path.join(backup_dir, "map_images")

                if db_replaced:
                    if os.path.exists(backup_db):
                        shutil.copy2(backup_db, MAP_DB)
                    elif os.path.exists(MAP_DB):
                        os.remove(MAP_DB)

                if images_replaced:
                    if os.path.exists(MAP_IMAGES_DIR):
                        shutil.rmtree(MAP_IMAGES_DIR)

                    if os.path.exists(backup_images):
                        shutil.copytree(backup_images, MAP_IMAGES_DIR)

        except Exception as restore_error:
            return f"移行失敗・復元にも失敗しました: {restore_error}", 500

        return f"移行失敗: {e}", 400

    finally:
        if stage_dir and os.path.exists(stage_dir):
            shutil.rmtree(stage_dir, ignore_errors=True)







# 🔥 必ず最後！！
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)


    