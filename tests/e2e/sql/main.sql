CREATE SCHEMA dashboard; CREATE SCHEMA qc_tms;
CREATE TABLE dashboard.recording_tms_api (
 tiket_id text, file_path text, julian_mis_date int, mis_date text, id text, prospect_id text,
 customer_id text, cust_name text, campaign text, agent_id text, status text, created_by text,
 created_time timestamp, created_date text, recording_customer_id text, recording_created_time text,
 a_number text, context text, source_api text, load_date timestamp, status_data text, error_message text,
 inserted_at timestamp, processed_at timestamp);
INSERT INTO dashboard.recording_tms_api (tiket_id,id,campaign,load_date,inserted_at)
SELECT 'T'||g,'ID'||g,'camp'||(g%3),(now() AT TIME ZONE 'Asia/Jakarta')::date - 1 + (g||' minutes')::interval, now()-(g||' minutes')::interval FROM generate_series(1,120) g;
CREATE TABLE qc_tms.qc_result_log (create_at timestamp, tanggal_data date, nama_file text, url_file text);
