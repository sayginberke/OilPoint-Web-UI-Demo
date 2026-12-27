CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'user',          -- 'user' ya da 'admin'
    qr_token TEXT NOT NULL UNIQUE,              -- makinede okutulan kod
    points INTEGER NOT NULL DEFAULT 0,
    no_limit INTEGER NOT NULL DEFAULT 0,        -- 1 = günlük sınır uygulanmaz
    limit_reset_at TEXT,                        -- yönetici bugünü sıfırladıysa zamanı
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS machines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL,
    location TEXT NOT NULL,
    oil_l REAL NOT NULL DEFAULT 0,
    oil_capacity_l REAL NOT NULL DEFAULT 100,
    water_l REAL NOT NULL DEFAULT 0,
    water_capacity_l REAL NOT NULL DEFAULT 50,
    api_key TEXT                                -- makinenin gizli anahtarı (X-Machine-Key)
);

CREATE TABLE IF NOT EXISTS deposits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    machine_id INTEGER NOT NULL REFERENCES machines(id),
    oil_l REAL NOT NULL,                        -- makinenin ayırdığı saf yağ
    other_l REAL NOT NULL DEFAULT 0,            -- su ya da yabancı madde
    points INTEGER NOT NULL,
    flagged INTEGER NOT NULL DEFAULT 0,         -- şüpheli döküm
    note TEXT,                                  -- 'mixed', 'limit' kodları (virgülle)
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rewards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sponsor TEXT NOT NULL,
    title TEXT NOT NULL,
    title_en TEXT,
    value TEXT NOT NULL DEFAULT '',
    value_en TEXT,
    cost INTEGER NOT NULL,
    stock INTEGER,                              -- NULL = sınırsız
    category TEXT NOT NULL DEFAULT 'alisveris',
    active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS redemptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    reward_id INTEGER NOT NULL REFERENCES rewards(id),
    code TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
