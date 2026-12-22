-- Uygulandıysa: (SELECT prosrc LIKE '%manages%' FROM pg_proc WHERE oid = 'visible_documents(bigint)'::regprocedure)
-- Yönetici, departmanı ne olursa olsun bütün şirket belgelerini görür. Kişilerin belgeleri kapalı kalır.
CREATE OR REPLACE FUNCTION visible_documents(p_user_id bigint) RETURNS SETOF bigint
LANGUAGE sql STABLE AS $$
    SELECT d.id
    FROM documents d JOIN users u ON u.id = p_user_id
    WHERE d.visibility = 'company'
       OR manages(u.id, d.owner_id)
       OR (d.visibility = 'department' AND d.department = u.department)
       OR EXISTS (SELECT FROM document_permissions p
                  WHERE p.document_id = d.id AND p.user_id = u.id)
$$;
