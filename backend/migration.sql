ALTER TABLE trade_data 
ADD COLUMN IF NOT EXISTS pdf_storage_path TEXT,
ADD COLUMN IF NOT EXISTS masked_9_columns JSONB,
ADD COLUMN IF NOT EXISTS verification_hash TEXT;

CREATE INDEX IF NOT EXISTS idx_trade_data_analysis_id ON trade_data(analysis_id);
