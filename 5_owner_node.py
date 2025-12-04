import sys
import os
import torch
import torch.nn as nn
import pandas as pd
from ssi_utils import SSIEntity, load_json, save_json
from key_manager import get_ganache_key
from fl_utils import HybridDL, preprocess_data, apply_ldp

# --- CONFIGURATION ---
config = load_json("system_config.json")

def run_owner_node(owner_index):
    # Map CLI arg (1, 2, 3) to Ganache Index (4, 5, 6)
    ganache_index = owner_index + 3
    
    owner_name = f"Owner_{owner_index}"
    vc_filename = f"vc_owner_{owner_index}.json"
    dataset_file = f"dataset_owner_{owner_index}.csv"
    
    print(f"--- Booting Up {owner_name} (Device {owner_index}) ---")

    # 1. Load Identity
    pkey = get_ganache_key(ganache_index)
    Owner = SSIEntity(owner_name, pkey, config['contract_address'])
    Owner.register_on_blockchain()

    # 2. Load Verified Credential
    if not os.path.exists(vc_filename):
        print(f"❌ Error: {vc_filename} not found. Did LG issue it?")
        return

    my_vc = load_json(vc_filename)
    print(f"[{owner_name}] VC Loaded: Issued by Local Gov.")

    # 3. Check Network for Analyst Request
    if not os.path.exists("msg_analyst_to_owner.json"):
        print(f"[{owner_name}] No requests found on the network.")
        return

    analyst_req = load_json("msg_analyst_to_owner.json")
    print(f"[{owner_name}] Received Connection Request from {analyst_req['sender_did']}")

    # 4. VERIFY ANALYST (Handshake Step 1) - MUST HAPPEN BEFORE TRAINING
    print(f"[{owner_name}] Verifying Analyst Identity...")
    
    # [cite_start]Paper: "O verifies A... using NIZKP" [cite: 309]
    is_zk_valid = Owner.verify_zk_proof(
        analyst_req['sender_address'], 
        analyst_req['challenge_context'], 
        analyst_req['proof_nizkp']
    )
    
    # [cite_start]Paper: "O accepts only the VC supplied by RI" [cite: 270]
    is_vc_valid = Owner.verify_vc_issuer(analyst_req['vc'])

    if is_zk_valid and is_vc_valid:
        print(f"[{owner_name}] ✅ Analyst Verified! Trust Established.")
        print(f"[{owner_name}] Starting Secure Federated Learning Process...")

        # --- DATA LOADING & PRIVACY (Section 5.3) ---
        if not os.path.exists(dataset_file):
            print(f"❌ Error: {dataset_file} not found. Run 'setup_data.py' first!")
            return

        print(f"[{owner_name}] Loading Local Medical Data...")
        raw_df = pd.read_csv(dataset_file)
        
        if raw_df.empty:
            print("❌ Dataset is empty.")
            return

        # [cite_start]Preprocessing: PCA -> Scaling -> SMOTE [cite: 377]
        print(f"[{owner_name}] Preprocessing data...")
        X_processed, y_processed = preprocess_data(raw_df)
        
        # [cite_start]Differential Privacy: Laplace Noise [cite: 378]
        print(f"[{owner_name}] Applying Local Differential Privacy (LDP)...")
        X_private = apply_ldp(X_processed, epsilon=2.0)
        
        # Convert to Tensors
        X_tensor = torch.FloatTensor(X_private)
        y_tensor = torch.FloatTensor(y_processed).unsqueeze(1)

        # --- LOCAL TRAINING (Hybrid DL) ---
        input_dim = X_private.shape[1]
        model = HybridDL(input_dim)
        criterion = nn.MSELoss()
        optimizer = torch.optim.Adam(model.parameters(), lr=0.001)

        print(f"[{owner_name}] Training Local Model...")
        epochs = 5 
        model.train()
        for epoch in range(epochs):
            optimizer.zero_grad()
            outputs = model(X_tensor)
            loss = criterion(outputs, y_tensor)
            loss.backward()
            optimizer.step()
        
        print(f"[{owner_name}] Training Complete. Loss: {loss.item():.4f}")

        # --- PREPARE REPLY (SSI Proof + FL Weights) ---
        
        # [cite_start]1. Extract Weights (LMP) [cite: 381]
        local_weights = model.state_dict()
        weights_serializable = {k: v.tolist() for k, v in local_weights.items()}

        # [cite_start]2. Generate SSI Reply Proof (PR_O) [cite: 312]
        reply_ctx = f"FL_ACCEPT_{owner_name}"
        proof_pr_o = Owner.generate_zk_proof(reply_ctx)

        # 3. Bundle Everything
        reply_packet = {
            "sender_did": Owner.did,
            "sender_address": Owner.address,
            "vc": my_vc,
            "proof_nizkp": proof_pr_o,      # Security Proof
            "challenge_context": reply_ctx,
            "status": "TRAINING_COMPLETE",
            "weights": weights_serializable, # FL Payload
            "meta": {"data_rows": len(X_processed)}
        }

        output_file = f"reply_{owner_name}.json"
        save_json(output_file, reply_packet)
        print(f"[{owner_name}] ✅ Reply sent: Included Proof + Local Weights. (Saved to {output_file})")

    else:
        print(f"[{owner_name}] ❌ Verification Failed. Ignoring Request.")

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python 5_owner_node.py <OWNER_INDEX (1, 2, or 3)>")
    else:
        idx = int(sys.argv[1])
        run_owner_node(idx)