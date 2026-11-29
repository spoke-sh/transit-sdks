use std::{env, fs};
use transit_client::{ClientConfig, Counter, Credential, ErrorKind};
use transit_station_sdk::{
    GrpcMetadata, GrpcMetadataValue, GrpcMethod, GrpcRequest, GrpcRequestOptions, GrpcShape,
    HttpHeader, HttpMethod, HttpPiece, HttpRequest, HttpRequestOptions,
    behavior::{Binding, FailurePolicy, Step},
    capture::{CaptureError, Declaration, Disposition, Request},
    catalog::Client,
    prepare_grpc, prepare_http,
    replay::{Item, Policy, Protocol, Reference},
};

fn frames(mut data: &[u8]) -> Vec<&[u8]> {
    let mut result = Vec::new();
    while !data.is_empty() {
        let (prefix, tail) = data.split_at(4);
        let size = u32::from_le_bytes(prefix.try_into().unwrap()) as usize;
        let (message, next) = tail.split_at(size);
        result.push(message);
        data = next;
    }
    result
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let [phase, url, base, namespace, revision, deadline, viewer]: [String; 7] = env::args()
        .skip(1)
        .collect::<Vec<_>>()
        .try_into()
        .expect("deployment arguments");
    let file = |suffix: &str| format!("{base}.{suffix}");
    let read = |suffix: &str| fs::read(file(suffix));
    let digest =
        |suffix: &str| -> [u8; 32] { read(suffix).unwrap().try_into().expect("fixture digest") };
    let binding = Binding::restore(&fs::read_to_string(file("binding"))?)?;
    let original = Declaration::restore(&fs::read_to_string(file("c-declaration"))?)?;
    let resource = binding.connection().scope().resource();
    let http = original.protocol() == Protocol::Http;
    let replay = phase == "replay";
    let principal = if replay {
        viewer.parse()?
    } else {
        binding.principal
    };
    assert!(!replay || principal != binding.principal);
    let credential = Credential::new(
        resource.realm(),
        principal,
        file(if replay { "c-reader-seed" } else { "seed" }),
    )?;
    let config = ClientConfig::growing(&url)?.with_timeout(10000)?;
    let mut client = Client::open(config, credential, binding.connection().clone(), None)?;
    if phase == "attempts" {
        client.create_capture(&original)?;
        client.configure_capture_attempts(&original, 2)?;
        return Ok(());
    }
    if phase == "followup" {
        let child = Declaration::restore(&fs::read_to_string(file("child"))?)?;
        let route = fs::read_to_string(file("c-route"))?;
        let trust = digest("c-trust");
        let metadata = read("metadata")?;
        let batch = read("batch")?;
        let request = |declaration| Request::new(declaration, &route, Some(&trust), &metadata, &batch);
        let parent = request(original)?;
        let child = request(child)?;
        let reason = transit_station_sdk::capture::Reason::Retry;
        let receipt = client.followup_capture(&parent, reason, &child)?;
        assert_eq!(receipt.ordinal, 2);
        assert_eq!(receipt.root, receipt.parent);
        assert_ne!(receipt.parent, receipt.child);
        assert_eq!(client.followup_capture(&parent, reason, &child)?, receipt);
        return Ok(());
    }
    let status: u16 = fs::read_to_string(file("status"))?.trim().parse()?;
    if replay {
        let wrong = original.replay(&[0; 32])?;
        match client.open_replay(&wrong, Policy::Captured) {
            Err(e) if e.kind != ErrorKind::UnknownOutcome => (),
            _ => panic!("foreign chain was not rejected"),
        }
        let reference = Reference::restore(&original.replay(&digest("c-chain"))?.save())?;
        let mut reader = client.open_replay(&reference, Policy::Captured)?;
        let expected = read("expected")?;
        let messages = frames(&expected);
        let mut bytes = Vec::new();
        let mut count = 0;
        for index in 0..reader.coverage().members {
            let Item::Member {
                ordinal,
                protocol,
                kind,
                data,
            } = reader.read()?
            else {
                panic!("early terminal")
            };
            assert_eq!(ordinal, index);
            assert_eq!(protocol, original.protocol());
            if http && kind == "request_head" {
                assert!(std::str::from_utf8(&data)?.contains("{{secrets.peer@1}}"));
            }
            if kind == "response_message" {
                count += 1;
            }
            if kind == "response_body" {
                bytes.extend_from_slice(&data);
            }
        }
        assert_eq!(count, if http { 0 } else { messages.len() });
        assert_eq!(bytes, messages.concat());
        let Item::Complete(terminal) = reader.read()? else {
            panic!("missing terminal")
        };
        assert_eq!(terminal.status, status);
        assert_eq!(&terminal.coverage, reader.coverage());
        assert_eq!(reader.completion().unwrap().status, status);
        assert!(matches!(reader.read(), Err(e) if e.kind == ErrorKind::Closed));
        reader.close()?;
        return Ok(());
    }
    let prepare = phase == "prepare";
    assert!(prepare || phase == "complete");
    if prepare {
        let (metadata, data) = if http {
            let request = HttpRequest {
                method: HttpMethod::Post,
                target: vec![HttpPiece::Literal("/committed".into())],
                headers: vec![HttpHeader {
                    name: "Authorization".into(),
                    value: vec![
                        HttpPiece::Literal("Bearer ".into()),
                        HttpPiece::Secret {
                            binding: "peer".into(),
                            version: 1,
                        },
                    ],
                }],
            };
            let body = read("c-body")?;
            let options = HttpRequestOptions {
                endpoint_revision: revision.parse()?,
                reconcile_before_ms: Counter::new(deadline.parse()?)?,
                max_attempts: 1,
            };
            let prepared =
                prepare_http(resource, namespace.parse()?, &request, &body, options, None)?;
            assert_eq!(prepared.body(), body);
            (prepared.metadata().to_vec(), prepared.body().to_vec())
        } else {
            let method = GrpcMethod {
                path: fs::read_to_string(file("c-method"))?,
                shape: GrpcShape::Unary,
                descriptor_digest: digest("c-descriptor"),
            };
            let metadata = vec![
                GrpcMetadata {
                    name: "authorization".into(),
                    value: GrpcMetadataValue::Secret {
                        binding: "peer".into(),
                        version: 1,
                    },
                },
                GrpcMetadata {
                    name: "x-original-bin".into(),
                    value: GrpcMetadataValue::Literal(vec![0, 255, 128]),
                },
            ];
            let batch = read("batch")?;
            let prepared = prepare_grpc(
                resource,
                namespace.parse()?,
                &GrpcRequest { method, metadata },
                &frames(&batch[8..]),
                GrpcRequestOptions {
                    endpoint_revision: revision.parse()?,
                    reconcile_before_ms: Counter::new(deadline.parse()?)?,
                    max_attempts: 1,
                },
                None,
            )?;
            assert_eq!(prepared.batch(), batch);
            (prepared.metadata().to_vec(), prepared.batch().to_vec())
        };
        assert_eq!(metadata, read("metadata")?);
        let route = fs::read_to_string(file("c-route"))?;
        let request = |trust| Request::new(original.clone(), &route, Some(trust), &metadata, &data);
        client.create_capture(&original)?;
        assert!(matches!(
            client.prepare_capture_member(&request(&[0; 32])?, 0),
            Err(CaptureError::Definite(_))
        ));
        let trust = digest("c-trust");
        let saved = request(&trust)?;
        let mut declaration = None;
        let mut last = false;
        for ordinal in 0..original.max_members() {
            let receipt = client.prepare_capture_member(&saved, ordinal)?;
            assert_eq!(receipt.ordinal, ordinal);
            assert_eq!(receipt, client.prepare_capture_member(&saved, ordinal)?);
            assert_eq!(
                *declaration.get_or_insert(receipt.declaration),
                receipt.declaration
            );
            if receipt.last {
                last = true;
                break;
            }
        }
        assert!(last);
    }
    let chain = if prepare {
        String::new()
    } else {
        digest("c-chain")
            .iter()
            .map(|byte| format!("{byte:02x}"))
            .collect()
    };
    let mut session = client.bind_behavior(binding)?;
    let mut step = Step::Recovering;
    for _ in 0..16 {
        if step != Step::Recovering {
            break;
        }
        step = session.step(FailurePolicy::BlockInput, |turn| {
            if prepare {
                if http {
                    for key in ["one", "two", "three", "four", "five"] {
                        turn.put(key.as_bytes(), &[255; 1024])?;
                    }
                }
                turn.freeze_request(&original)?;
                turn.journal(b"capture request")?;
            } else {
                let outcome = turn.complete_caller(&original)?;
                if http {
                    turn.put(b"http-result", b"observed")?;
                }
                assert_eq!(outcome.disposition, Disposition::Observed);
                assert!(
                    outcome.effect.is_some()
                        && outcome.attempt.is_some()
                        && outcome.coverage.members > 0
                );
                assert_eq!(
                    outcome.terminal.unwrap().code,
                    u32::from(status) + u32::from(!http)
                );
                assert_eq!(outcome.coverage.chain, chain);
            }
            Ok(())
        })?;
    }
    assert_eq!(step, Step::Committed);
    Ok(())
}
