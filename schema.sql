PRAGMA foreign_keys=ON;
CREATE TABLE sources(sha TEXT PRIMARY KEY,file_path TEXT NOT NULL,bytes INTEGER NOT NULL,mtime_ns INTEGER NOT NULL);
CREATE TABLE pages(page_id TEXT PRIMARY KEY,trade TEXT NOT NULL,set_id TEXT NOT NULL,sheet TEXT NOT NULL,pdf_page INTEGER NOT NULL,title TEXT,sha TEXT NOT NULL REFERENCES sources,width REAL,height REAL,disposition TEXT,gaps TEXT,UNIQUE(set_id,pdf_page));
CREATE TABLE blocks(id INTEGER PRIMARY KEY,page_id TEXT NOT NULL REFERENCES pages,heading TEXT NOT NULL,box TEXT NOT NULL,origin TEXT NOT NULL,source_key TEXT);
CREATE INDEX blocks_page ON blocks(page_id);
CREATE TABLE checks(event INTEGER PRIMARY KEY,page_id TEXT NOT NULL REFERENCES pages,sha TEXT NOT NULL REFERENCES sources,scope TEXT NOT NULL,row_key TEXT NOT NULL,label TEXT NOT NULL,field TEXT NOT NULL,record_id TEXT,box TEXT NOT NULL,original_present INTEGER NOT NULL,original_json TEXT NOT NULL,reading_json TEXT NOT NULL,status TEXT NOT NULL CHECK(status IN ('confirmed','corrected','added','open')),method TEXT NOT NULL,reason TEXT NOT NULL,checked_at TEXT NOT NULL,prior_event INTEGER REFERENCES checks(event),image TEXT);
CREATE INDEX checks_lookup ON checks(page_id,sha,scope,row_key,field,event);
CREATE UNIQUE INDEX one_successor ON checks(prior_event) WHERE prior_event IS NOT NULL;
CREATE UNIQUE INDEX one_initial ON checks(page_id,sha,scope,row_key,field) WHERE prior_event IS NULL;
CREATE TRIGGER no_edit BEFORE UPDATE ON checks BEGIN SELECT RAISE(ABORT,'Append a review event to preserve history'); END;
CREATE TRIGGER no_delete BEFORE DELETE ON checks BEGIN SELECT RAISE(ABORT,'Review history is append only'); END;
CREATE VIEW current_checks AS SELECT c.*,p.set_id,p.trade,p.sheet,p.pdf_page FROM checks c JOIN pages p ON c.page_id=p.page_id AND c.sha=p.sha WHERE NOT EXISTS(SELECT 1 FROM checks later WHERE later.prior_event=c.event);
CREATE VIEW corrections AS SELECT * FROM checks WHERE status='corrected' OR prior_event IS NOT NULL;
CREATE VIEW schedule_coverage AS SELECT page_id,scope,COUNT(DISTINCT row_key) as rows_reviewed,COUNT(*) as fields_reviewed,SUM(status='open') as fields_open FROM current_checks GROUP BY page_id,scope;

CREATE TABLE related_open(page_id TEXT NOT NULL,row_key TEXT NOT NULL,open_event INTEGER REFERENCES checks(event),PRIMARY KEY(page_id,row_key,open_event));
