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
                self.assertEqual(labels[0]["exact_count"],2)
                self.assertFalse(labels[0]["auto_eligible"])
                self.assertEqual(found[0]["suggested_label"],label)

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

    def test_release_and_video_corroboration_from_reported_search(self):
        release=result("Dutch Force - Another Day Another Riff [High Contrast ...",
                       "Another Day Another Riff. Dutch Force. Release Date. 2026-12-11. Label. High Contrast Recordings (Be Yourself Music).",
                       "beatport.com","/release/another-day-another-riff/7704123")
        video=result("Dutch Force - Another Day Another Riff (Extended Mix) [HIGH ...",
                     "J’AIME TRANCE *Release: 11-12-2026* *Label: HIGH CONTRAST RECORDINGS* *Catalog N° HCR484D* ...",
                     "youtube.com","/watch?v=R_bFXe68NGE")
        found,labels=suggest_labels([release,video],"Dutch Force","Another Day Another Riff (Extended Mix)","Another Day Another Riff")
        self.assertEqual(len(labels),1)
        self.assertEqual(labels[0]["label"],"High Contrast Recordings (Be Yourself Music)")
        self.assertEqual(labels[0]["domain_count"],2)
        self.assertEqual(labels[0]["exact_count"],1)
        self.assertFalse(labels[0]["auto_eligible"])
        self.assertEqual(labels[0]["sources"][0]["domain"],"beatport.com")
        self.assertTrue(all(r["suggested_label"]==labels[0]["label"] for r in found))

    def test_artist_collaboration_and_ep_suffix(self):
        results=[result("Ronski Speed, Paul van Dyk, Key4050 - Walk On The Sun (Extended) - Chart Stats",
                        "LabelVANDIT RECORDS Preview Buy","beatstats.com")]
        found,labels=suggest_labels(results,"Paul Van Dyk X Key4050 X Ronski Speed","Walk On The Sun (Extended)","Walk On The Sun")
        self.assertEqual(labels[0]["label"],"VANDIT RECORDS")
        self.assertFalse(labels[0]["auto_eligible"])
        ep=result("Eximinds & Olga Murphy — Fourth Dimension","Label: EXIMINDS AIRLINES · Released: 11 December 2026","playednext.com","/morceaux/1897987-eximinds-and-olga-murphy-fourth-dimension")
        self.assertEqual(suggest_labels([ep],"Eximinds & Olga Murphy","Fourth Dimension (Extended Mix)","Fourth Dimension EP")[1][0]["label"],"EXIMINDS AIRLINES")

    def test_rejects_secondary_only_auto_and_contradictory_mix(self):
        video=result("Track (Extended Mix) by Artist","*Label: Example Records*","youtube.com","/watch?v=123")
        short=result("Track (Extended Mix) by Artist","Label: Example Records","youtu.be","/123")
        secondary=result("Track (Extended Mix) by Artist","Label: Example Records","beatstats.com")
        primary=result("Track (Radio Edit) by Artist [Example Records]","","beatport.com","/release/track/1")
        found,labels=suggest_labels([video,short,secondary,primary],"Artist","Track (Extended Mix)")
        self.assertFalse(labels[0]["auto_eligible"])
        self.assertEqual(labels[0]["domain_count"],2)
        self.assertNotIn("suggested_label",found[-1])
        direct=result("Track (Extended Mix) by Artist [Example Records]","","beatport.com","/track/track/1")
        self.assertFalse(suggest_labels([video,direct,result("Track (Extended Mix) by Artist","Label: Different Records","beatstats.com")],"Artist","Track (Extended Mix)")[1][0]["auto_eligible"])

    def test_parenthetical_conflicting_qualifiers_do_not_merge(self):
        entries=[result("Track by Artist [Example Records (UK)]","","beatport.com","/release/track/1"),
                 result("Track by Artist","Label: Example Records (US)","beatstats.com"),
                 result("Track by Artist","Label: Example Records","youtube.com","/watch?v=1")]
        _,labels=suggest_labels(entries,"Artist","Track")
        self.assertEqual(len(labels),3)
        self.assertTrue(all(not label["auto_eligible"] for label in labels))

    def test_beatport_never_acts_as_automatic_source_with_other_catalogs(self):
        manual=result("Track (Extended Mix) by Artist [Example Records]","","beatport.com")
        catalog=result("Track (Extended Mix) by Artist","Label: Example Records","traxsource.com")
        secondary=result("Track (Extended Mix) by Artist","Label: Example Records","beatstats.com")
        _,labels=suggest_labels([manual,catalog],"Artist","Track (Extended Mix)")
        self.assertFalse(labels[0]["auto_eligible"])
        _,labels=suggest_labels([manual,catalog,secondary],"Artist","Track (Extended Mix)")
        self.assertTrue(labels[0]["auto_eligible"])
        self.assertEqual(labels[0]["sources"][0]["domain"],"traxsource.com")
