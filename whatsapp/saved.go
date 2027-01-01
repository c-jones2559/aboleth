package main

import (
	"database/sql"
	"fmt"
	"regexp"
	"strings"
	"time"

	_ "modernc.org/sqlite"
)

// aboleth reads this file (whatsapp.py) and never writes to it. A new message always gets a higher rowid, which is how
// aboleth finds what's new, so nothing here may replace a row.
const tables = `
	CREATE TABLE IF NOT EXISTS messages (chat TEXT, id TEXT, at REAL, mine INTEGER, author TEXT, text TEXT, PRIMARY KEY (chat, id));
	CREATE INDEX IF NOT EXISTS by_time ON messages (at);
	CREATE TABLE IF NOT EXISTS names (id TEXT PRIMARY KEY, name TEXT);
	CREATE TABLE IF NOT EXISTS notes (name TEXT PRIMARY KEY, value TEXT);`

type message struct {
	chat, id string
	at       float64
	mine     bool
	author   string
	text     string
}

type saved struct{ *sql.DB }

func openSaved(path string) (*saved, error) {
	db, err := sql.Open("sqlite", "file:"+path+"?_pragma=busy_timeout(30000)")
	if err != nil {
		return nil, err
	}
	db.SetMaxOpenConns(1)
	if _, err := db.Exec(tables); err != nil {
		db.Close()
		return nil, err
	}
	return &saved{db}, nil
}

func (s *saved) inOneGo(do func(*sql.Tx) error) error {
	tx, err := s.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()
	if err := do(tx); err != nil {
		return err
	}
	return tx.Commit()
}

// add saves messages. One that's there already only gets its words changed, and one that was deleted on WhatsApp stays.
func (s *saved) add(rows []message) error {
	return s.inOneGo(func(tx *sql.Tx) error {
		for _, m := range rows {
			if _, err := tx.Exec("INSERT INTO messages VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (chat, id) DO UPDATE SET text = excluded.text",
				m.chat, m.id, m.at, m.mine, m.author, m.text); err != nil {
				return err
			}
		}
		return nil
	})
}

var onlyNumber = regexp.MustCompile(`^[+\d\s().-]*$`)

func changed(tx *sql.Tx) error {
	_, err := tx.Exec("INSERT OR REPLACE INTO notes VALUES ('renamed', ?)", fmt.Sprint(time.Now().UnixNano()))
	return err
}

// setNames notes what people and groups are called, and when any of that last changed.
func (s *saved) setNames(names map[string]string) error {
	return s.inOneGo(func(tx *sql.Tx) error {
		var total int64
		for id, name := range names {
			name = strings.Join(strings.Fields(name), " ")
			if onlyNumber.MatchString(name) {
				continue
			}
			done, err := tx.Exec("INSERT INTO names VALUES (?, ?) ON CONFLICT (id) DO UPDATE SET name = excluded.name WHERE name <> excluded.name", id, name)
			if err != nil {
				return err
			}
			n, _ := done.RowsAffected()
			total += n
		}
		if total == 0 {
			return nil
		}
		return changed(tx)
	})
}

// withoutNumber is the ids that don't say whose phone number they are.
func (s *saved) withoutNumber() (found []string) {
	rows, err := s.Query("SELECT chat FROM messages WHERE chat LIKE '%@lid' UNION SELECT author FROM messages WHERE author LIKE '%@lid'")
	if err != nil {
		return nil
	}
	defer rows.Close()
	for rows.Next() {
		var id string
		if rows.Scan(&id) == nil {
			found = append(found, id)
		}
	}
	return found
}

// join puts everything under a person's old id under their new one.
func (s *saved) join(old, now string) error {
	return s.inOneGo(func(tx *sql.Tx) error {
		for _, do := range []string{
			"UPDATE OR IGNORE messages SET chat = ?2 WHERE chat = ?1",
			"DELETE FROM messages WHERE chat = ?1 AND ?2 <> ''", // the ones that were there under both
			"UPDATE messages SET author = ?2 WHERE author = ?1",
			"INSERT OR IGNORE INTO names SELECT ?2, name FROM names WHERE id = ?1",
			"DELETE FROM names WHERE id = ?1 AND ?2 <> ''",
		} {
			if _, err := tx.Exec(do, old, now); err != nil {
				return err
			}
		}
		return changed(tx)
	})
}

func (s *saved) count() (n int) {
	s.QueryRow("SELECT count(*) FROM messages").Scan(&n)
	return n
}

func (s *saved) note(name string) (value string) {
	s.QueryRow("SELECT value FROM notes WHERE name = ?", name).Scan(&value)
	return value
}

func (s *saved) setNote(name, value string) {
	if _, err := s.Exec("INSERT OR REPLACE INTO notes VALUES (?, ?)", name, value); err != nil {
		fmt.Println("Couldn't save:", err)
	}
}
