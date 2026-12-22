CREATE SCHEMA dashboard;
CREATE TABLE dashboard.recording_tms_api (tiket_id text, file_path text, id text);
INSERT INTO dashboard.recording_tms_api VALUES
 ('T1','/rec/a1.gsm','A1'),('T2','/rec/b1.gsm','A1'),('T2','/rec/b2.gsm','A1'),
 ('T3','/rec/hilang.gsm','A1'),('T4',NULL,'A1'),('T9','/rec/hilang.gsm','Z');
INSERT INTO dashboard.recording_tms_api SELECT 'X'||g,'/rec/a1.gsm','BIG' FROM generate_series(1,21) g;
