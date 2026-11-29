use serde_json::{Value, json};
use std::{env, fs, thread, time::Duration};
use transit_client::{ClientConfig, Credential};
use transit_sdk_examples::{counter, requester, table_service};
use transit_station_sdk::{
    behavior::{Binding, FailurePolicy, Step},
    catalog::Client,
};

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<_> = env::args().skip(1).collect();
    let (path, role, mut remaining) = match args.as_slice() {
        [path, role] => (path, role, 1u64),
        [path, role, flag, n] if flag == "--commits" => (path, role, n.parse()?),
        _ => return Err("expected CONFIG service|requester|table [--commits N]".into()),
    };
    if remaining == 0 {
        return Err("commit count must be positive".into());
    }
    let handler = match role.as_str() {
        "service" => counter,
        "requester" => requester,
        "table" => table_service,
        _ => return Err("unknown counter role".into()),
    };
    let config: Value = serde_json::from_slice(&fs::read(path)?)?;
    let binding = Binding::restore(&config["binding"].to_string())?;
    let peer = Binding::restore(&config["peer_binding"].to_string())?;
    let client_config = ClientConfig::growing(config["url"].as_str().ok_or("missing url")?)?;
    let credential = Credential::new(
        binding.connection().scope().resource().realm(),
        binding.principal,
        config["seed_file"].as_str().ok_or("missing seed_file")?,
    )?;
    let mut client = Client::open(
        client_config,
        credential,
        binding.connection().clone(),
        None,
    )?;
    let target = if role == "table" {
        binding.clone()
    } else {
        peer
    };
    let mut session = client.bind_behavior(binding)?;
    session.bootstrap()?;
    while remaining > 0 {
        match session.step(FailurePolicy::BlockInput, |turn| handler(turn, &target))? {
            Step::Committed => {
                println!("{}", json!({"completed":session.progress()?.completed}));
                remaining -= 1;
            }
            Step::Idle => thread::sleep(Duration::from_millis(20)),
            Step::Recovering => continue,
            Step::Blocked => return Err("counter input blocked".into()),
        }
    }
    Ok(())
}
