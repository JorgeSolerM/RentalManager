"""Privacy semantics, independent of directive spelling/order and HTTP header casing."""
import pytest

def assert_private_no_store(value):
    directives={part.strip().lower().split('=',1)[0] for part in value.split(',')}
    assert {'private','no-store'} <= directives
    assert 'public' not in directives

@pytest.mark.parametrize('value',['private, no-store','NO-STORE, PRIVATE','private,no-cache,no-store,max-age=0'])
def test_equivalent_private_directives(value):assert_private_no_store(value)

@pytest.mark.parametrize('value',['private','no-store, public','public,private,no-store','max-age=3600',''])
def test_unsafe_cache_headers_fail(value):
    with pytest.raises(AssertionError):assert_private_no_store(value)

@pytest.mark.parametrize('path',['/','/gantt/','/persons/','/properties/','/expenses/'])
def test_administrative_responses_prohibit_storage(client,path):
    response=client.get(path)
    assert response.status_code==200
    assert_private_no_store(response.headers['cache-control'])
