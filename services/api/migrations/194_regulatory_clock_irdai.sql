-- The insurance regulator's copy of an incident report (IRDAI guidelines, 2026,
-- policy 2.10, clause 3.6). Replaces the list 193 set with one regime more.
ALTER TABLE case_regulatory_clocks DROP CONSTRAINT IF EXISTS case_regulatory_clocks_regime_check;
ALTER TABLE case_regulatory_clocks ADD CONSTRAINT case_regulatory_clocks_regime_check CHECK (regime IN (
    'cert_in', 'rbi_cyber_incident', 'sebi_cscrf', 'sebi_cscrf_portal', 'irdai_copy',
    'telecom_initial', 'telecom_details', 'telecom_critical', 'dpdp_board',
    'nis2_early_warning', 'nis2_notification', 'nis2_final_report', 'dora_initial',
    'dora_intermediate', 'dora_final', 'gdpr_art33', 'sec_8k_item_105'
));
