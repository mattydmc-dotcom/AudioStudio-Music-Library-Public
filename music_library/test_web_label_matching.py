import unittest
from .web_label_matching import suggest_labels

def result(title,description,domain="beatport.com",path="/track/track/1"):
    return {"title":title,"description":description,"url":"https://www."+domain+path}

class WebLabelTests(unittest.TestCase):
    def test_examples_from_music_search(self):
        for artist,title,label,description in [
            ("Alatheia","Luminous Silence (Extended Mix)","Extrema Global Music","Label: Extrema Global Music · Genre: Trance"),
            ("Amir Farhoodi, Saleh","Zayra - Original Mix","JOOF Aura","LabelJOOF AURA Preview Buy"),
            ("Andy Woldman, Romansmitarello","Orion Ascend","Krafted Underground","Label. Krafted Underground. BPM 122")
        ]:
            with self.subTest(title=title):
                heading=title+" by "+artist
                entries=[result(heading+" ["+label+"] | Beatport",""),
                         result(heading+" - BeatStats",description,"beatstats.com")]
                found,labels=suggest_labels(entries,artist,title)
                self.assertEqual(len(labels),1)
                self.assertEqual(labels[0]["label"],label)
                self.assertEqual(labels[0]["exact_count"],1)
                self.assertFalse(labels[0]["auto_eligible"])
                self.assertEqual(len(labels[0]["sources"]),2)
                self.assertEqual(found[0]["suggested_label"],label)

    def test_distinct_catalogs_require_explicit_same_release(self):
        heading = "Track (Extended Mix) by Artist"
        one = result(heading + " [Example Records]", "Release: Target EP · Genre: Trance")
        two = result(heading, "Album: Target EP · Label: Example Records", "traxsource.com")
        mirror = result(heading, "Release: Target EP · Label: Example Records", "beatstats.com")
        def proposal(entries, album):
            return suggest_labels(entries, "Artist", "Track (Extended Mix)", album)[1][0]
        self.assertFalse(proposal([one, mirror], "Target EP")["auto_eligible"])
        eligible = proposal([mirror, one, two], "Target EP")
        self.assertTrue(eligible["auto_eligible"])
        self.assertEqual((eligible["exact_count"], eligible["release_count"]), (2, 2))
        self.assertEqual(eligible["sources"][0]["domain"], "beatport.com")
        for album in ("", "Track"):
            self.assertFalse(proposal([one, two], album)["auto_eligible"])
        for desc in ("Album: Target EP Anniversary · Label: Example Records",
                     "From Target EP; Release: Winter Compilation · Label: Example Records",
                     "Album: Target EP · Release: Winter Compilation · Label: Example Records",
                     "Target EP in our top tracks; Label: Example Records"):
            with self.subTest(desc=desc):
                self.assertFalse(proposal([one, dict(two, description=desc)], "Target EP")["auto_eligible"])
        wrong_mix = dict(two, title="Track (Radio Edit) by Artist")
        self.assertFalse(proposal([one, wrong_mix], "Target EP")["auto_eligible"])

    def test_mismatch_and_untrusted_result(self):
        entries=[result("Track (Radio Edit) by Artist","Label: Incorrect Records"),
                 result("Track (Extended Mix) by Other Artist","Label: Incorrect Records","beatport.com","/artist/other/1"),
                 result("Track (Extended Mix) by Different","Label: Incorrect Records"),
                 result("Track (Extended Mix) by Artist","Label: Incorrect Records","example.com")]
        found,labels=suggest_labels(entries,"Artist","Track (Extended Mix)")
        self.assertEqual(labels,[])
        self.assertTrue(all("suggested_label" not in r for r in found))

    def test_single_domain_conflicts_and_rich_snippets(self):
        one=result("Track (Extended Mix) by Artist","")
        one["label_text"]=["Etichetta: Example Records"]
        two=result("Track (Extended Mix) by Artist","Label: Example Records","beatport.com","/track/track/2")
        found,labels=suggest_labels([one,two],"Artist","Track (Extended Mix)")
        self.assertEqual(labels[0]["label"],"Example Records")
        self.assertFalse(labels[0]["auto_eligible"])
        conflicting=result("Track (Extended Mix) by Artist","Label: Another Records","beatstats.com")
        self.assertEqual(len(suggest_labels([one,conflicting],"Artist","Track (Extended Mix)")[1]),2)
        two=result("Track (Extended Mix) by Artist","Label: Example Records","beatstats.com")
        ambiguous=result("Track (Extended Mix) by Artist [Example Records]","Label: Another Records","beatport.com","/track/other/3")
        self.assertFalse(suggest_labels([one,two,ambiguous],"Artist","Track (Extended Mix)")[1][0]["auto_eligible"])

    def test_unspecified_local_version_cannot_auto_apply_from_remix(self):
        results=[result("Track (Remix) by Artist","Label: Example Records"),
                 result("Track (Remix) by Artist","Label: Example Records","beatstats.com")]
        found,labels=suggest_labels(results,"Artist","Track")
        self.assertEqual(found[0]["label_match"],"review")
        self.assertFalse(labels[0]["auto_eligible"])

    def test_weak_release_only_for_review(self):
        release=result("Track by Artist [Example Records]","","beatport.com","/release/track/2")
        found,labels=suggest_labels([release],"Artist","Track (Extended Mix)")
        self.assertEqual(found[0]["label_match"],"review")
        self.assertFalse(labels[0]["auto_eligible"])
        self.assertFalse(suggest_labels([release],"Artist","Track (Extended Mix)","Different EP")[1])
