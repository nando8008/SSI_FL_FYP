import time
import glob
import torch
import numpy as np
from ssi_utils import SSIEntity, load_json, save_json
from key_manager import get_ganache_key

def run_persistent_analyst():
    # --- SETUP ---
    config = load_json("system_config.json")
    PKEY_A = get_ganache_key(3)
    Analyst = SSIEntity("Data Analyst", PKEY_A, config['contract_address'])
    Analyst.register_on_blockchain()

    # --- PHASE 1: SEND REQUEST (From old 4_analyst_node.py) ---
    print("\n--- [Analyst] Phase 1: Broadcasting Connection Request ---")
    
    # In a real app, we'd generate a fresh challenge every session
    challenge_msg = f"FL_SESSION_{int(time.time())}"
    
    # Generate NIZKP Proof (PR_A)
    proof_pr_a = Analyst.generate_zk_proof(challenge_msg)
    
    # Load VC (Issued by RI)
    if not glob.glob("vc_analyst.json"):
        print("❌ Error: VC not found. Run 2_ri_node.py first.")
        return
    vc_analyst = load_json("vc_analyst.json")

    connection_request = {
        "sender_did": Analyst.did,
        "sender_address": Analyst.address,
        "vc": vc_analyst,
        "proof_nizkp": proof_pr_a,
        "challenge_context": challenge_msg
    }
    
    save_json("msg_analyst_to_owner.json", connection_request)
    print(f"[Analyst] Request sent. Waiting for 3 Owners to train models...")

    # --- PHASE 2: LISTENING LOOP (The "Server" Behavior) ---
    # The paper describes the Cloud Agent waiting for messages [cite: 349]
    required_replies = 3
    print(f"\n--- [Analyst] Phase 2: Listening for {required_replies} Replies ---")
    
    while True:
        reply_files = glob.glob("reply_Owner_*.json")
        count = len(reply_files)
        
        print(f"\r   > Status: Received {count}/{required_replies} replies...", end="")
        
        if count >= required_replies:
            print("\n   ✅ Target reached! Processing replies...")
            break
        
        # Wait 5 seconds before checking again
        time.sleep(5)

    # --- PHASE 3: VERIFICATION & AGGREGATION (From old 6_analyst_verify.py) ---
    print("\n--- [Analyst] Phase 3: Verification & Aggregation ---")
    
    authenticated_owners = []
    global_weights = None
    total_samples = 0
    
    for filename in reply_files:
        reply = load_json(filename)
        sender = reply['sender_did']
        
        # 1. Security Check (SSI + NIZKP)
        is_zk = Analyst.verify_zk_proof(reply['sender_address'], reply['challenge_context'], reply['proof_nizkp'])
        is_vc = Analyst.verify_vc_issuer(reply['vc'])
        
        if is_zk and is_vc:
            print(f"   ✅ Verified update from {sender}")
            authenticated_owners.append(sender)
            
            # 2. Federated Averaging (Math)
            local_weights = {k: torch.tensor(v) for k, v in reply['weights'].items()}
            num_samples = reply['meta']['data_rows']
            
            if global_weights is None:
                global_weights = {k: v * num_samples for k, v in local_weights.items()}
            else:
                for k in global_weights.keys():
                    global_weights[k] += local_weights[k] * num_samples
            total_samples += num_samples
        else:
            print(f"   ❌ Rejected update from {sender} (Security Failed)")

    # Finalize
    if global_weights:
        for k in global_weights.keys():
            global_weights[k] = global_weights[k] / total_samples
        
        torch.save(global_weights, "global_model_final.pth")
        print("\n✅ [Success] Global Model Aggregated and Saved.")
    else:
        print("\n❌ [Failure] No valid models received.")

if __name__ == "__main__":
    run_persistent_analyst()