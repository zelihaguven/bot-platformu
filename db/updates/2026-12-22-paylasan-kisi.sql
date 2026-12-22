-- Paylaşılan botun kimden geldiği ve açılıp açılmadığı. Bir kez çalıştırılır.
-- Daha önce paylaşılmış botları kimin gönderdiği bilinmez; onlar kişinin diğer botları arasında kalır.
ALTER TABLE bots
    ADD COLUMN shared_by bigint REFERENCES users ON DELETE SET NULL,
    ADD COLUMN unopened boolean NOT NULL DEFAULT false;
